"""Discovery, Skill Listings, Recommendations, and Admin Catalog Blueprint (FR-11..14, FR-20).

Provides HTML pages (extending `base.html`, matching `accounts.py`, `profiles.py`,
and `messaging.py`) and connects `app.py` to the trained `recommender/` engine with
automatic raw-SQL fallback so existing API contracts remain 100% compatible.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from auth import current_user, page_admin_required, page_login_required
from db import execute, get_db, query
from queries import POPULAR_USERS, RECOMMENDATIONS, SEARCH_USERS

discovery = Blueprint("discovery", __name__)

PROFICIENCIES = ("BEGINNER", "INTERMEDIATE", "ADVANCED")
SKILL_TYPES = ("OFFER", "LEARN")

_CACHED_MODEL: Any = None
_MODEL_LOADED = False


def _get_trained_model():
    """Load the persisted recommender model once per worker process."""
    global _CACHED_MODEL, _MODEL_LOADED
    if _MODEL_LOADED:
        return _CACHED_MODEL
    _MODEL_LOADED = True
    try:
        from recommender import load_trained_model

        base = Path(__file__).resolve().parent / "recommender"
        for folder in ("artifacts_large", "artifacts"):
            candidate = base / folder
            if (candidate / "model.joblib").exists():
                _CACHED_MODEL = load_trained_model(candidate)
                break
    except Exception:
        _CACHED_MODEL = None
    return _CACHED_MODEL


def run_ml_search(
    q: str,
    skill_type: str,
    category: str,
    proficiency: str,
    min_rating: float,
    page: int,
    limit: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Run FR-12 hybrid BM25 + typo-tolerant search via `recommender/` over live MySQL."""
    try:
        from recommender import DataLoader, SearchFilters, SearchPipeline

        snap = DataLoader.from_db_module()
        pipe = SearchPipeline(snap)
        filters = SearchFilters(
            query=q,
            skill_type=skill_type,
            category=category,
            min_proficiency=proficiency,
            min_rating=min_rating,
            page=page,
            limit=limit,
        )
        return pipe.search(filters)
    except Exception:
        return None


def run_ml_recommendations(user_id: int, limit: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Run FR-14 trained personalized recommendations via `recommender/` over live MySQL."""
    try:
        from recommender import DataLoader, RecommenderPipeline

        snap = DataLoader.from_db_module()
        model = _get_trained_model()
        pipe = RecommenderPipeline(snap, model=model)
        return pipe.recommend(user_id, limit=limit)
    except Exception:
        return None


def _page_number() -> int:
    raw = request.args.get("page", "1")
    return int(raw) if raw.isdigit() and 0 < int(raw) < 10000 else 1


def _categories() -> List[str]:
    rows = query("SELECT DISTINCT category FROM Skill WHERE is_active=TRUE ORDER BY category") or []
    return [r["category"] for r in rows]


def _popular_payload() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    users = query(POPULAR_USERS + " LIMIT 10") or []
    skills = (
        query(
            """SELECT s.skill_id, s.skill_name, s.category, COUNT(*) AS offers
            FROM Skill s
            JOIN UserSkill us USING(skill_id)
            JOIN `User` u ON u.user_id=us.user_id
            WHERE s.is_active=TRUE AND us.is_active=TRUE
              AND us.skill_type='OFFER' AND u.status='ACTIVE'
            GROUP BY s.skill_id
            ORDER BY offers DESC, s.skill_id
            LIMIT 5"""
        )
        or []
    )
    return users, skills


# ------------------------------------------------------------------ FR-12: Search Page
@discovery.get("/discover")
def search_page():
    q = request.args.get("q", "").strip()[:100]
    skill_type = request.args.get("type", "OFFER")
    if skill_type not in SKILL_TYPES:
        skill_type = "OFFER"
    category = request.args.get("category", "").strip()[:80]
    proficiency = request.args.get("proficiency", "")
    if proficiency not in ("",) + PROFICIENCIES:
        proficiency = ""
    try:
        min_rating = float(request.args.get("min_rating", "0") or 0)
    except ValueError:
        min_rating = 0.0
    min_rating = max(0.0, min(5.0, min_rating))
    page = _page_number()

    configured = query("SELECT setting_value FROM SystemSetting WHERE setting_key='search_limit'", one=True)
    limit = int(configured["setting_value"]) if configured else 20

    ml_out = run_ml_search(q, skill_type, category, proficiency, min_rating, page, limit=limit)
    if ml_out is not None:
        results = ml_out["results"]
        total_matches = ml_out["total_matches"]
        pages = max(1, -(-total_matches // max(1, limit)))
        engine = "hybrid_bm25"
    else:
        like = "%" + q + "%"
        offset = (page - 1) * limit
        results = (
            query(
                SEARCH_USERS,
                (
                    skill_type,
                    like,
                    like,
                    like,
                    like,
                    category,
                    category,
                    proficiency,
                    proficiency,
                    min_rating,
                    limit,
                    offset,
                ),
            )
            or []
        )
        total_matches = len(results)
        pages = page + (1 if len(results) == limit else 0)
        engine = "sql"

    return render_template(
        "discovery/search.html",
        results=results,
        total_matches=total_matches,
        categories=_categories(),
        proficiencies=PROFICIENCIES,
        q=q,
        skill_type=skill_type,
        category=category,
        proficiency=proficiency,
        min_rating=min_rating,
        page=page,
        pages=pages,
        engine=engine,
    )


# ------------------------------------------------------------------ FR-13 & FR-14: For You Page
@discovery.get("/for-you")
def for_you_page():
    popular_users, top_skills = _popular_payload()
    me = current_user()
    recommended: List[Dict[str, Any]] = []
    rec_fallback = False
    rec_model = "sql"

    if me is not None:
        uid = me["user_id"]
        configured = query("SELECT setting_value FROM SystemSetting WHERE setting_key='recommendation_limit'", one=True)
        rec_limit = min(10, int(configured["setting_value"])) if configured else 10
        ml_rec = run_ml_recommendations(uid, limit=rec_limit)
        if ml_rec is not None:
            recommended = ml_rec["users"]
            rec_fallback = bool(ml_rec["fallback"])
            rec_model = str(ml_rec.get("model", "hybrid"))
        else:
            rows = query(RECOMMENDATIONS, (uid, uid, uid, uid)) or []
            rec_fallback = not bool(rows)
            if rec_fallback:
                sql = POPULAR_USERS.replace(
                    "WHERE u.status='ACTIVE'",
                    "WHERE u.status='ACTIVE' AND u.user_id<>%s AND NOT EXISTS ("
                    "SELECT 1 FROM ExchangeRequestUsers ex WHERE ex.status IN ('PENDING','ACCEPTED') "
                    "AND ((ex.requester_id=%s AND ex.recipient_id=u.user_id) "
                    "OR (ex.recipient_id=%s AND ex.requester_id=u.user_id)))",
                )
                rows = query(sql + " LIMIT 10", (uid, uid, uid)) or []
            for row in rows:
                row["reason"] = (
                    f"Offers {row['offered_matches']} of your wanted skills; wants {row['wanted_matches']} skills you offer."
                    if not rec_fallback
                    else "Popular active user shown because no skill matches were found."
                )
            recommended = rows[:rec_limit]

    return render_template(
        "discovery/for_you.html",
        popular_users=popular_users,
        top_skills=top_skills,
        recommended=recommended,
        rec_fallback=rec_fallback,
        rec_model=rec_model,
    )


# ------------------------------------------------------------------ FR-11: My Skill Listings
@discovery.route("/my-skills", methods=["GET", "POST"])
@page_login_required
def my_skills_page():
    uid = g.user["user_id"]

    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "add":
            sid_raw = request.form.get("skill_id", "")
            kind = request.form.get("skill_type", "")
            level = request.form.get("proficiency", "BEGINNER")
            desc = request.form.get("description", "").strip()[:5000]
            if not sid_raw.isdigit() or kind not in SKILL_TYPES or level not in PROFICIENCIES:
                flash("Please choose a valid skill, listing type, and proficiency.", "error")
            else:
                sid = int(sid_raw)
                if not query("SELECT skill_id FROM Skill WHERE skill_id=%s AND is_active=TRUE", (sid,), one=True):
                    flash("Selected skill is not active.", "error")
                else:
                    old = query(
                        "SELECT user_skill_id,is_active FROM UserSkill "
                        "WHERE user_id=%s AND skill_id=%s AND skill_type=%s FOR UPDATE",
                        (uid, sid, kind),
                        one=True,
                    )
                    if old and old["is_active"]:
                        flash("You already have an active listing for that skill and type.", "error")
                    elif old:
                        execute(
                            "UPDATE UserSkill SET is_active=TRUE,proficiency=%s,description=%s WHERE user_skill_id=%s",
                            (level, desc, old["user_skill_id"]),
                        )
                        get_db().commit()
                        flash("Previous listing reactivated.", "success")
                    else:
                        execute(
                            "INSERT INTO UserSkill (user_id,skill_id,skill_type,proficiency,description) "
                            "VALUES (%s,%s,%s,%s,%s)",
                            (uid, sid, kind, level, desc),
                        )
                        get_db().commit()
                        flash("Skill listing added.", "success")
        elif action == "edit":
            lid_raw = request.form.get("user_skill_id", "")
            level = request.form.get("proficiency", "")
            desc = request.form.get("description", "").strip()[:5000]
            if lid_raw.isdigit() and level in PROFICIENCIES:
                lid = int(lid_raw)
                row = query("SELECT user_id FROM UserSkill WHERE user_skill_id=%s FOR UPDATE", (lid,), one=True)
                if row and row["user_id"] == uid:
                    execute(
                        "UPDATE UserSkill SET proficiency=%s,description=%s WHERE user_skill_id=%s",
                        (level, desc, lid),
                    )
                    get_db().commit()
                    flash("Listing updated.", "success")
                else:
                    abort(403)
            else:
                flash("Invalid proficiency level.", "error")
        elif action == "remove":
            lid_raw = request.form.get("user_skill_id", "")
            if lid_raw.isdigit():
                lid = int(lid_raw)
                row = query("SELECT user_id FROM UserSkill WHERE user_skill_id=%s FOR UPDATE", (lid,), one=True)
                if row and row["user_id"] == uid:
                    execute("UPDATE UserSkill SET is_active=FALSE WHERE user_skill_id=%s", (lid,))
                    get_db().commit()
                    flash("Listing deactivated.", "success")
                else:
                    abort(403)
        return redirect(url_for("discovery.my_skills_page"))

    listings = (
        query(
            """SELECT us.user_skill_id, us.skill_id, s.skill_name, s.category,
                      us.skill_type, us.proficiency, us.description
            FROM UserSkill us
            JOIN Skill s ON s.skill_id=us.skill_id
            WHERE us.user_id=%s AND us.is_active=TRUE AND s.is_active=TRUE
            ORDER BY us.skill_type, s.skill_name""",
            (uid,),
        )
        or []
    )
    catalog = query("SELECT skill_id, skill_name, category FROM Skill WHERE is_active=TRUE ORDER BY category, skill_name") or []

    return render_template(
        "discovery/my_skills.html",
        listings=listings,
        catalog=catalog,
        proficiencies=PROFICIENCIES,
    )


# ------------------------------------------------------------------ FR-20: Admin Skill Catalog
@discovery.route("/admin/skills", methods=["GET", "POST"])
@page_admin_required
def admin_skills_page():
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "create":
            name = request.form.get("skill_name", "").strip()[:100]
            cat = request.form.get("category", "").strip()[:80]
            desc = request.form.get("description", "").strip()[:5000]
            if not name or not cat:
                flash("Skill name and category are required.", "error")
            elif query("SELECT skill_id FROM Skill WHERE LOWER(skill_name)=LOWER(%s)", (name,), one=True):
                flash(f"Skill '{name}' already exists.", "error")
            else:
                execute("INSERT INTO Skill(skill_name,category,description) VALUES(%s,%s,%s)", (name, cat, desc))
                get_db().commit()
                flash(f"Added skill '{name}'.", "success")
        elif action == "edit":
            sid_raw = request.form.get("skill_id", "")
            name = request.form.get("skill_name", "").strip()[:100]
            cat = request.form.get("category", "").strip()[:80]
            desc = request.form.get("description", "").strip()[:5000]
            if sid_raw.isdigit() and name and cat:
                sid = int(sid_raw)
                if query("SELECT skill_id FROM Skill WHERE LOWER(skill_name)=LOWER(%s) AND skill_id<>%s", (name, sid), one=True):
                    flash(f"Skill '{name}' already exists.", "error")
                else:
                    execute(
                        "UPDATE Skill SET skill_name=%s,category=%s,description=%s WHERE skill_id=%s",
                        (name, cat, desc, sid),
                    )
                    get_db().commit()
                    flash("Skill updated.", "success")
            else:
                flash("Skill name and category are required.", "error")
        elif action in ("deactivate", "reactivate"):
            sid_raw = request.form.get("skill_id", "")
            if sid_raw.isdigit():
                sid = int(sid_raw)
                active_flag = action == "reactivate"
                execute("UPDATE Skill SET is_active=%s WHERE skill_id=%s", (active_flag, sid))
                get_db().commit()
                flash("Skill reactivated." if active_flag else "Skill deactivated.", "success")
        return redirect(url_for("discovery.admin_skills_page"))

    skills = (
        query(
            """SELECT s.skill_id, s.skill_name, s.category, s.description, s.is_active,
                      SUM(CASE WHEN us.is_active=TRUE AND us.skill_type='OFFER' AND u.status='ACTIVE' THEN 1 ELSE 0 END) AS offer_count,
                      SUM(CASE WHEN us.is_active=TRUE AND us.skill_type='LEARN' AND u.status='ACTIVE' THEN 1 ELSE 0 END) AS learn_count
            FROM Skill s
            LEFT JOIN UserSkill us ON us.skill_id=s.skill_id
            LEFT JOIN `User` u ON u.user_id=us.user_id
            GROUP BY s.skill_id
            ORDER BY s.is_active DESC, s.category, s.skill_name"""
        )
        or []
    )
    return render_template("discovery/admin_skills.html", skills=skills)
