"""Standalone FR-11 (User Skill Listings) and FR-20 (Admin Skill Catalog) module.

Enforces all Milestone 2 & Milestone 3 business rules and integrity constraints:
  - IR-03: UNIQUE(user_id, skill_id, skill_type); users may both OFFER and LEARN the same skill.
  - IR-12: Referenced skills and listings are deactivated (`is_active = False`) instead of deleted.
  - M3 Appendix #2: Re-adding a previously deactivated listing reactivates the same row,
    preserving `user_skill_id` referenced by earlier exchanges.
  - FR-20: Only ACTIVE ADMIN users may create, edit, or deactivate catalog skills.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from .config import PROFICIENCY_ORDER, VALID_SKILL_TYPES
from .data import DataLoader, PlatformSnapshot


class CatalogError(Exception):
    """Domain error with an HTTP-compatible status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ValidationError(CatalogError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 400)


class ForbiddenError(CatalogError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 403)


class NotFoundError(CatalogError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 404)


class ConflictError(CatalogError):
    def __init__(self, message: str) -> None:
        super().__init__(message, 409)


class SkillCatalogModule:
    """Standalone service for FR-11 (`UserSkill`) and FR-20 (`Skill`)."""

    def __init__(self, snapshot: PlatformSnapshot) -> None:
        # Work on defensive copies of Skill and UserSkill so callers' snapshots remain clean
        self.snapshot = snapshot
        self.skills: pd.DataFrame = snapshot.skills.copy().reset_index(drop=True)
        self.user_skills: pd.DataFrame = snapshot.user_skills.copy().reset_index(drop=True)

    @classmethod
    def from_csv(cls, data_dir: str = "data") -> "SkillCatalogModule":
        return cls(DataLoader.from_csv(data_dir))

    @classmethod
    def from_synthetic(cls, scale: str = "small", seed: int = 302) -> "SkillCatalogModule":
        return cls(DataLoader.from_synthetic(scale=scale, seed=seed))

    # ------------------------------------------------------------------ auth helpers
    def _require_active_user(self, user_id: int) -> pd.Series:
        matches = self.snapshot.users[self.snapshot.users["user_id"] == int(user_id)]
        if not len(matches):
            raise NotFoundError(f"User {user_id} not found.")
        row = matches.iloc[0]
        if str(row["status"]) != "ACTIVE":
            raise ForbiddenError("Only ACTIVE accounts may perform this action.")
        return row

    def _require_admin(self, admin_id: int) -> pd.Series:
        row = self._require_active_user(admin_id)
        if str(row["role"]) != "ADMIN":
            raise ForbiddenError("Administrator access is required.")
        return row

    # ------------------------------------------------------------------ FR-20: Admin Skill Catalog
    def list_skills(
        self,
        include_inactive: bool = False,
        category: str = "",
        query: str = "",
    ) -> List[Dict[str, Any]]:
        """List catalog skills with active OFFER/LEARN listing counts."""
        df = self.skills if include_inactive else self.skills[self.skills["is_active"]]
        cat_f = category.strip().lower()
        q_f = query.strip().lower()

        active_user_ids = set(self.snapshot.active_user_ids())
        active_us = self.user_skills[
            self.user_skills["is_active"] & self.user_skills["user_id"].isin(active_user_ids)
        ]

        rows: List[Dict[str, Any]] = []
        for row in df.itertuples(index=False):
            sid = int(row.skill_id)
            sname = str(row.skill_name)
            scat = str(row.category)
            if cat_f and scat.lower() != cat_f:
                continue
            if q_f and (q_f not in sname.lower() and q_f not in scat.lower()):
                continue
            sub_us = active_us[active_us["skill_id"] == sid]
            rows.append(
                {
                    "skill_id": sid,
                    "skill_name": sname,
                    "category": scat,
                    "description": str(row.description or ""),
                    "is_active": bool(row.is_active),
                    "offer_count": int((sub_us["skill_type"] == "OFFER").sum()),
                    "learn_count": int((sub_us["skill_type"] == "LEARN").sum()),
                    "total_listings": int((self.user_skills["skill_id"] == sid).sum()),
                }
            )
        rows.sort(key=lambda r: (r["skill_name"].lower(), r["skill_id"]))
        return rows

    def create_skill(
        self,
        admin_id: int,
        skill_name: str,
        category: str,
        description: str = "",
    ) -> Dict[str, Any]:
        """FR-20: Add a new skill to the shared catalog."""
        self._require_admin(admin_id)
        name = (skill_name or "").strip()
        cat = (category or "").strip()
        desc = (description or "").strip()
        if not name or len(name) > 100:
            raise ValidationError("skill_name must be 1–100 non-empty characters.")
        if not cat or len(cat) > 80:
            raise ValidationError("category must be 1–80 non-empty characters.")
        if len(desc) > 5000:
            raise ValidationError("description must be at most 5000 characters.")

        if (self.skills["skill_name"].str.lower() == name.lower()).any():
            raise ConflictError(f"Skill '{name}' already exists.")

        next_id = int(self.skills["skill_id"].max()) + 1 if len(self.skills) else 1
        new_row = {
            "skill_id": next_id,
            "skill_name": name,
            "category": cat,
            "description": desc,
            "is_active": True,
        }
        self.skills = pd.concat([self.skills, pd.DataFrame([new_row])], ignore_index=True)
        return new_row

    def update_skill(
        self,
        admin_id: int,
        skill_id: int,
        skill_name: Optional[str] = None,
        category: Optional[str] = None,
        description: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """FR-20: Edit an existing skill's name, category, description, or active state."""
        self._require_admin(admin_id)
        idx_list = self.skills.index[self.skills["skill_id"] == int(skill_id)].tolist()
        if not idx_list:
            raise NotFoundError(f"Skill {skill_id} not found.")
        idx = idx_list[0]

        if skill_name is not None:
            name = skill_name.strip()
            if not name or len(name) > 100:
                raise ValidationError("skill_name must be 1–100 non-empty characters.")
            dup = (self.skills["skill_name"].str.lower() == name.lower()) & (
                self.skills["skill_id"] != int(skill_id)
            )
            if dup.any():
                raise ConflictError(f"Skill '{name}' already exists.")
            self.skills.at[idx, "skill_name"] = name

        if category is not None:
            cat = category.strip()
            if not cat or len(cat) > 80:
                raise ValidationError("category must be 1–80 non-empty characters.")
            self.skills.at[idx, "category"] = cat

        if description is not None:
            desc = description.strip()
            if len(desc) > 5000:
                raise ValidationError("description must be at most 5000 characters.")
            self.skills.at[idx, "description"] = desc

        if is_active is not None:
            self.skills.at[idx, "is_active"] = bool(is_active)

        row = self.skills.loc[idx]
        return {
            "skill_id": int(row["skill_id"]),
            "skill_name": str(row["skill_name"]),
            "category": str(row["category"]),
            "description": str(row["description"] or ""),
            "is_active": bool(row["is_active"]),
        }

    def delete_or_deactivate_skill(self, admin_id: int, skill_id: int) -> Dict[str, Any]:
        """FR-20 & IR-12: Deactivate a skill used in listings; delete only if completely unreferenced."""
        self._require_admin(admin_id)
        idx_list = self.skills.index[self.skills["skill_id"] == int(skill_id)].tolist()
        if not idx_list:
            raise NotFoundError(f"Skill {skill_id} not found.")
        idx = idx_list[0]

        is_referenced = bool((self.user_skills["skill_id"] == int(skill_id)).any())
        if is_referenced:
            self.skills.at[idx, "is_active"] = False
            return {"skill_id": int(skill_id), "action": "deactivated", "is_active": False}

        self.skills = self.skills.drop(index=idx).reset_index(drop=True)
        return {"skill_id": int(skill_id), "action": "deleted", "is_active": False}

    # ------------------------------------------------------------------ FR-11: User Skill Listings
    def list_user_listings(self, user_id: int, include_inactive: bool = False) -> List[Dict[str, Any]]:
        """List a user's OFFER and LEARN skill listings joined with Skill catalog info."""
        us = self.user_skills[self.user_skills["user_id"] == int(user_id)]
        if not include_inactive:
            us = us[us["is_active"]]

        skill_map = {
            int(r.skill_id): (str(r.skill_name), str(r.category), bool(r.is_active))
            for r in self.skills.itertuples(index=False)
        }
        rows: List[Dict[str, Any]] = []
        for r in us.itertuples(index=False):
            sid = int(r.skill_id)
            sname, scat, sactive = skill_map.get(sid, ("", "", False))
            if not include_inactive and not sactive:
                continue
            rows.append(
                {
                    "user_skill_id": int(r.user_skill_id),
                    "user_id": int(r.user_id),
                    "skill_id": sid,
                    "skill_name": sname,
                    "category": scat,
                    "skill_type": str(r.skill_type),
                    "proficiency": str(r.proficiency or ""),
                    "description": str(r.description or ""),
                    "is_active": bool(r.is_active),
                }
            )
        rows.sort(key=lambda x: x["user_skill_id"])
        return rows

    def create_or_reactivate_listing(
        self,
        user_id: int,
        skill_id: int,
        skill_type: str,
        proficiency: str = "BEGINNER",
        description: str = "",
    ) -> Dict[str, Any]:
        """FR-11 & Appendix #2: Create a listing or reactivate a previously deactivated row."""
        self._require_active_user(user_id)
        if skill_type not in VALID_SKILL_TYPES:
            raise ValidationError(f"skill_type must be one of {VALID_SKILL_TYPES}.")
        if proficiency not in PROFICIENCY_ORDER:
            raise ValidationError(f"proficiency must be one of {tuple(PROFICIENCY_ORDER)}.")
        desc = (description or "").strip()
        if len(desc) > 5000:
            raise ValidationError("description must be at most 5000 characters.")

        skill_match = self.skills[(self.skills["skill_id"] == int(skill_id)) & self.skills["is_active"]]
        if not len(skill_match):
            raise NotFoundError(f"Active skill {skill_id} not found.")

        existing = self.user_skills[
            (self.user_skills["user_id"] == int(user_id))
            & (self.user_skills["skill_id"] == int(skill_id))
            & (self.user_skills["skill_type"] == skill_type)
        ]
        if len(existing):
            idx = existing.index[0]
            if bool(self.user_skills.at[idx, "is_active"]):
                raise ConflictError("This listing already exists.")
            # Reactivate existing row to preserve user_skill_id referenced by past exchanges
            self.user_skills.at[idx, "is_active"] = True
            self.user_skills.at[idx, "proficiency"] = proficiency
            self.user_skills.at[idx, "description"] = desc
            lid = int(self.user_skills.at[idx, "user_skill_id"])
            return {
                "user_skill_id": lid,
                "user_id": int(user_id),
                "skill_id": int(skill_id),
                "skill_type": skill_type,
                "proficiency": proficiency,
                "description": desc,
                "is_active": True,
                "reactivated": True,
            }

        next_lid = int(self.user_skills["user_skill_id"].max()) + 1 if len(self.user_skills) else 1
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        new_row = {
            "user_skill_id": next_lid,
            "user_id": int(user_id),
            "skill_id": int(skill_id),
            "skill_type": skill_type,
            "proficiency": proficiency,
            "description": desc,
            "created_at": pd.Timestamp(now),
            "is_active": True,
        }
        self.user_skills = pd.concat([self.user_skills, pd.DataFrame([new_row])], ignore_index=True)
        return {
            "user_skill_id": next_lid,
            "user_id": int(user_id),
            "skill_id": int(skill_id),
            "skill_type": skill_type,
            "proficiency": proficiency,
            "description": desc,
            "is_active": True,
            "reactivated": False,
        }

    def update_listing(
        self,
        user_id: int,
        user_skill_id: int,
        proficiency: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        """FR-11: Edit proficiency and/or description of an owned active listing."""
        self._require_active_user(user_id)
        idx_list = self.user_skills.index[self.user_skills["user_skill_id"] == int(user_skill_id)].tolist()
        if not idx_list:
            raise NotFoundError(f"Listing {user_skill_id} not found.")
        idx = idx_list[0]
        if int(self.user_skills.at[idx, "user_id"]) != int(user_id):
            raise ForbiddenError("Only the owner may edit this listing.")
        if not bool(self.user_skills.at[idx, "is_active"]):
            raise ConflictError("Cannot edit an inactive listing; re-add it to reactivate.")

        if proficiency is not None:
            if proficiency not in PROFICIENCY_ORDER:
                raise ValidationError(f"proficiency must be one of {tuple(PROFICIENCY_ORDER)}.")
            self.user_skills.at[idx, "proficiency"] = proficiency
        if description is not None:
            desc = description.strip()
            if len(desc) > 5000:
                raise ValidationError("description must be at most 5000 characters.")
            self.user_skills.at[idx, "description"] = desc

        row = self.user_skills.loc[idx]
        return {
            "user_skill_id": int(row["user_skill_id"]),
            "user_id": int(row["user_id"]),
            "skill_id": int(row["skill_id"]),
            "skill_type": str(row["skill_type"]),
            "proficiency": str(row["proficiency"]),
            "description": str(row["description"] or ""),
            "is_active": bool(row["is_active"]),
        }

    def _is_listing_referenced(self, user_skill_id: int) -> bool:
        lid = int(user_skill_id)
        ex = self.snapshot.exchanges
        if len(ex) and (
            (ex["requester_skill_id"] == lid).any() or (ex["recipient_skill_id"] == lid).any()
        ):
            return True
        convs = self.snapshot.conversations
        if len(convs) and "initiated_from_user_skill_id" in convs.columns:
            if (convs["initiated_from_user_skill_id"].dropna().astype(int) == lid).any():
                return True
        return False

    def remove_listing(
        self,
        user_id: int,
        user_skill_id: int,
        hard_delete_if_unused: bool = False,
    ) -> Dict[str, Any]:
        """FR-11 & IR-12: Deactivate a listing (always deactivated if referenced by exchanges/conversations)."""
        self._require_active_user(user_id)
        idx_list = self.user_skills.index[self.user_skills["user_skill_id"] == int(user_skill_id)].tolist()
        if not idx_list:
            raise NotFoundError(f"Listing {user_skill_id} not found.")
        idx = idx_list[0]
        if int(self.user_skills.at[idx, "user_id"]) != int(user_id):
            raise ForbiddenError("Only the owner may remove this listing.")

        referenced = self._is_listing_referenced(user_skill_id)
        if hard_delete_if_unused and not referenced:
            self.user_skills = self.user_skills.drop(index=idx).reset_index(drop=True)
            return {"user_skill_id": int(user_skill_id), "action": "deleted", "is_active": False}

        self.user_skills.at[idx, "is_active"] = False
        return {"user_skill_id": int(user_skill_id), "action": "deactivated", "is_active": False}

    def to_snapshot(self) -> PlatformSnapshot:
        """Return an updated PlatformSnapshot reflecting current catalog/listing mutations."""
        return PlatformSnapshot(
            users=self.snapshot.users,
            profiles=self.snapshot.profiles,
            skills=self.skills.copy(),
            user_skills=self.user_skills.copy(),
            conversations=self.snapshot.conversations,
            exchanges=self.snapshot.exchanges,
            reviews=self.snapshot.reviews,
            reports=self.snapshot.reports,
            settings=self.snapshot.settings,
            reference_time=self.snapshot.reference_time,
        )


def create_catalog_blueprint(catalog: SkillCatalogModule, url_prefix: str = "/api/catalog"):
    """Optional standalone Flask Blueprint for FR-11 & FR-20 (not registered in app.py)."""
    from flask import Blueprint, abort, g, jsonify, request  # type: ignore

    bp = Blueprint("catalog", __name__, url_prefix=url_prefix)

    @bp.errorhandler(CatalogError)
    def handle_catalog_error(err: CatalogError):
        return jsonify(error=err.message), err.status_code

    def _actor_id() -> int:
        user = getattr(g, "user", None)
        if not user or "user_id" not in user:
            abort(401, "Authentication required.")
        return int(user["user_id"])

    @bp.get("/listings")
    def my_listings():
        return jsonify(catalog.list_user_listings(_actor_id()))

    @bp.post("/listings")
    def add_listing():
        data = request.get_json() or {}
        res = catalog.create_or_reactivate_listing(
            user_id=_actor_id(),
            skill_id=int(data.get("skill_id", 0)),
            skill_type=str(data.get("skill_type", "")),
            proficiency=str(data.get("proficiency", "BEGINNER")),
            description=str(data.get("description", "")),
        )
        return jsonify(res), 201

    @bp.route("/listings/<int:lid>", methods=["PATCH", "DELETE"])
    def mutate_listing(lid: int):
        uid = _actor_id()
        if request.method == "DELETE":
            return jsonify(catalog.remove_listing(uid, lid))
        data = request.get_json() or {}
        return jsonify(
            catalog.update_listing(
                user_id=uid,
                user_skill_id=lid,
                proficiency=data.get("proficiency"),
                description=data.get("description"),
            )
        )

    @bp.get("/admin/skills")
    def admin_list_skills():
        catalog._require_admin(_actor_id())
        return jsonify(catalog.list_skills(include_inactive=True))

    @bp.post("/admin/skills")
    def admin_create_skill():
        data = request.get_json() or {}
        res = catalog.create_skill(
            admin_id=_actor_id(),
            skill_name=str(data.get("skill_name", "")),
            category=str(data.get("category", "")),
            description=str(data.get("description", "")),
        )
        return jsonify(res), 201

    @bp.route("/admin/skills/<int:sid>", methods=["PATCH", "DELETE"])
    def admin_mutate_skill(sid: int):
        uid = _actor_id()
        if request.method == "DELETE":
            return jsonify(catalog.delete_or_deactivate_skill(uid, sid))
        data = request.get_json() or {}
        return jsonify(
            catalog.update_skill(
                admin_id=uid,
                skill_id=sid,
                skill_name=data.get("skill_name"),
                category=data.get("category"),
                description=data.get("description"),
                is_active=data.get("is_active"),
            )
        )

    return bp
