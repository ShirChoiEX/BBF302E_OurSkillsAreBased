"""Unit and integration tests for the standalone recommender & search module."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from recommender import (
    ConflictError,
    DataLoader,
    DiscoveryModule,
    ForbiddenError,
    NotFoundError,
    PlatformSnapshot,
    PopularityPipeline,
    RecommenderPipeline,
    SearchFilters,
    SearchPipeline,
    SkillCatalogModule,
    SystemSettings,
    TrainingConfig,
    UserFeatureStore,
    ValidationError,
    load_trained_model,
    train_pipeline,
)
from recommender.data import _normalize_tables


def _build_in_memory_fixture() -> PlatformSnapshot:
    """Deterministic 50-user fixture used when `data/*.csv` is not checked into the repo."""
    rng = np.random.default_rng(302)
    base = datetime(2025, 12, 1, 0, 0, 0)
    ref = datetime(2026, 12, 6, 0, 0, 0)

    skill_catalog = [
        (1, "Guitar", "Music"),
        (2, "English", "Languages"),
        (3, "Python", "Programming"),
        (4, "Piano", "Music"),
        (5, "German", "Languages"),
        (6, "Spanish", "Languages"),
        (7, "JavaScript", "Programming"),
        (8, "Machine Learning", "Data & AI"),
        (9, "Excel", "Data & AI"),
        (10, "Graphic Design", "Design"),
        (11, "Photography", "Photography & Video"),
        (12, "Baking", "Cooking & Food"),
        (13, "Yoga", "Sports & Fitness"),
        (14, "Chess", "Games & Hobbies"),
        (15, "Public Speaking", "Business & Career"),
    ]
    skills_df = pd.DataFrame(
        [(sid, name, cat, f"Learn and practice {name}.", 1) for sid, name, cat in skill_catalog],
        columns=["skill_id", "skill_name", "category", "description", "is_active"],
    )

    users_rows, profiles_rows = [], []
    for uid in range(1, 51):
        role = "ADMIN" if uid <= 2 else "USER"
        if uid in (45, 46, 47):
            status = "PENDING"
        elif uid in (48, 49):
            status = "BANNED"
        elif uid == 50:
            status = "DELETED"
        else:
            status = "ACTIVE"
        created = base + timedelta(days=int(uid * 2))
        last_act = ref - timedelta(days=int(rng.integers(1, 25))) if status == "ACTIVE" else created
        deleted = ref - timedelta(days=5) if status == "DELETED" else None
        users_rows.append(
            (uid, f"user{uid}@example.com", f"user{uid}", "hash", f"User {uid}", role, status, created, created, last_act, deleted)
        )
        profiles_rows.append(
            (uid, f"Bio for user{uid} interested in skills." if uid >= 3 else "", "", f"c{uid}@example.com", "+1000000", last_act)
        )

    users_df = pd.DataFrame(
        users_rows,
        columns=["user_id", "email", "username", "password_hash", "full_name", "role", "status", "verified_at", "created_at", "last_active_at", "deleted_at"],
    )
    profiles_df = pd.DataFrame(
        profiles_rows,
        columns=["user_id", "bio", "profile_image_url", "contact_email", "contact_phone", "updated_at"],
    )

    # Create deterministic UserSkill listings (user 1 has none for cold-start test; user 4 has skill 3 LEARN & skill 5 OFFER, not skill 1 OFFER)
    us_rows = []
    lid = 1
    profs = ["BEGINNER", "INTERMEDIATE", "ADVANCED"]
    for uid in range(3, 45):
        if uid == 4:
            offers = [5, 6, 14]
            learns = [3, 7, 8]
        else:
            offers = sorted(rng.choice(range(1, 16), size=3, replace=False).tolist())
            learns = sorted(rng.choice(range(1, 16), size=2, replace=False).tolist())
        for sid in offers:
            us_rows.append((lid, uid, int(sid), "OFFER", profs[lid % 3], f"Teaching skill {sid}", base + timedelta(days=uid + 3), 1))
            lid += 1
        for sid in learns:
            us_rows.append((lid, uid, int(sid), "LEARN", profs[lid % 3], f"Learning skill {sid}", base + timedelta(days=uid + 4), 1))
            lid += 1
    us_df = pd.DataFrame(
        us_rows,
        columns=["user_skill_id", "user_id", "skill_id", "skill_type", "proficiency", "description", "created_at", "is_active"],
    )

    # Build chronological conversations, exchanges, and reviews
    offer_by_user = {}
    for r in us_rows:
        if r[3] == "OFFER":
            offer_by_user.setdefault(r[1], []).append(r[0])

    conv_rows, ex_rows, rev_rows = [], [], []
    cid, rid, rev_id = 1, 1, 1
    seen_pairs = set()
    for step in range(110):
        u = int(rng.integers(3, 44))
        v = int(rng.integers(3, 44))
        if u == v:
            continue
        pair = (min(u, v), max(u, v))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        ts = base + timedelta(days=60 + step * 2.5)
        u_off = offer_by_user[pair[0]][0]
        v_off = offer_by_user[pair[1]][0]
        conv_rows.append((cid, pair[0], pair[1], v_off, ts))
        status = "COMPLETED" if step % 5 != 0 else ("ACCEPTED" if step % 10 == 0 else "PENDING")
        resp = ts + timedelta(hours=2) if status in ("COMPLETED", "ACCEPTED") else None
        comp = ts + timedelta(days=3) if status == "COMPLETED" else None
        ex_rows.append((rid, cid, pair[0], pair[1], u_off, v_off, status, "", ts + timedelta(hours=1), resp, comp))
        if status == "COMPLETED":
            rev_rows.append((rev_id, rid, pair[0], pair[1], int(rng.integers(3, 6)), "Great!", comp + timedelta(hours=4)))
            rev_id += 1
            rev_rows.append((rev_id, rid, pair[1], pair[0], int(rng.integers(3, 6)), "Helpful!", comp + timedelta(hours=5)))
            rev_id += 1
        cid += 1
        rid += 1

    # Ensure user 4's first OFFER listing is referenced by an exchange for IR-12 test
    u4_first_offer = offer_by_user[4][0]
    u5_first_offer = offer_by_user[5][0]
    if (4, 5) not in seen_pairs:
        ts = base + timedelta(days=90)
        conv_rows.append((cid, 4, 5, u5_first_offer, ts))
        ex_rows.append((rid, cid, 4, 5, u4_first_offer, u5_first_offer, "COMPLETED", "", ts + timedelta(hours=1), ts + timedelta(hours=2), ts + timedelta(days=2)))

    convs_df = pd.DataFrame(conv_rows, columns=["conversation_id", "user_low_id", "user_high_id", "initiated_from_user_skill_id", "created_at"])
    ex_df = pd.DataFrame(ex_rows, columns=["request_id", "conversation_id", "requester_id", "recipient_id", "requester_skill_id", "recipient_skill_id", "status", "note", "created_at", "responded_at", "completed_at"])
    rev_df = pd.DataFrame(rev_rows, columns=["review_id", "exchange_request_id", "reviewer_id", "reviewed_user_id", "rating", "comment", "created_at"])
    rep_df = pd.DataFrame(
        [(1, 3, 7, None, "Spam", "", "RESOLVED", 1, base + timedelta(days=100))],
        columns=["report_id", "reporter_id", "reported_user_id", "conversation_id", "reason", "details", "status", "handled_by_id", "created_at"],
    )
    settings_df = pd.DataFrame(
        [
            ("rating_weight", 0.35, "", 1, ref),
            ("exchange_weight", 0.25, "", 1, ref),
            ("skill_match_weight", 0.25, "", 1, ref),
            ("activity_weight", 0.15, "", 1, ref),
            ("search_limit", 20.0, "", 1, ref),
            ("recommendation_limit", 10.0, "", 1, ref),
        ],
        columns=["setting_key", "setting_value", "description", "updated_by_id", "updated_at"],
    )
    return _normalize_tables(
        {
            "User": users_df,
            "UserProfile": profiles_df,
            "Skill": skills_df,
            "UserSkill": us_df,
            "Conversation": convs_df,
            "ExchangeRequest": ex_df,
            "Review": rev_df,
            "Report": rep_df,
            "SystemSetting": settings_df,
        },
        reference_time=ref,
    )


class TestRecommenderAndSearchModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = Path(__file__).resolve().parent.parent.parent
        data_dir = cls.repo_root / "data"
        cls.snapshot = DataLoader.from_csv(data_dir) if (data_dir / "User.csv").exists() else _build_in_memory_fixture()
        cls.store = UserFeatureStore(cls.snapshot)
        cls.search_pipe = SearchPipeline(cls.snapshot, feature_store=cls.store)
        cls.pop_pipe = PopularityPipeline(cls.snapshot, feature_store=cls.store)
        cls.rec_pipe = RecommenderPipeline(cls.snapshot, feature_store=cls.store)

    def test_config_validation(self) -> None:
        with self.assertRaises(ValueError):
            SystemSettings(rating_weight=1.5)
        with self.assertRaises(ValueError):
            SystemSettings(search_limit=0)
        with self.assertRaises(ValueError):
            SearchFilters(skill_type="INVALID")
        with self.assertRaises(ValueError):
            SearchFilters(min_rating=5.5)

    def test_privacy_and_active_user_eligibility(self) -> None:
        # Private contact columns must never be loaded into PlatformSnapshot.profiles
        self.assertNotIn("contact_email", self.snapshot.profiles.columns)
        self.assertNotIn("contact_phone", self.snapshot.profiles.columns)

        inactive_ids = set(
            self.snapshot.users.loc[self.snapshot.users["status"] != "ACTIVE", "user_id"].astype(int).tolist()
        )
        self.assertTrue(len(inactive_ids) > 0, "Sample data should contain PENDING/BANNED/DELETED users.")

        # Popularity leaderboard must never include inactive users
        pop_ids = {r["user_id"] for r in self.pop_pipe.leaderboard()}
        self.assertTrue(pop_ids.isdisjoint(inactive_ids))

        # Search must never include inactive users
        search_res = self.search_pipe.search(SearchFilters(query="", skill_type="OFFER", limit=100))
        search_ids = {r["user_id"] for r in search_res["results"]}
        self.assertTrue(search_ids.isdisjoint(inactive_ids))

        # Recommendations must never include inactive users, self, or active-exchange partners
        viewer_id = 4
        blocked = self.store.blocked_partners.get(viewer_id, set())
        rec_res = self.rec_pipe.recommend(viewer_id, limit=50)
        rec_ids = {r["user_id"] for r in rec_res["users"]}
        self.assertNotIn(viewer_id, rec_ids)
        self.assertTrue(rec_ids.isdisjoint(inactive_ids))
        self.assertTrue(rec_ids.isdisjoint(blocked))

    def test_temporal_slice_has_zero_future_leakage(self) -> None:
        cutoff = datetime(2026, 6, 1, 0, 0, 0)
        cut_ts = pd.Timestamp(cutoff)
        sliced = self.snapshot.slice_before(cutoff)

        self.assertTrue((sliced.users["created_at"] < cut_ts).all())
        self.assertTrue((sliced.user_skills["created_at"] < cut_ts).all())
        self.assertTrue((sliced.conversations["created_at"] < cut_ts).all())
        self.assertTrue((sliced.exchanges["created_at"] < cut_ts).all())
        self.assertTrue((sliced.reviews["created_at"] < cut_ts).all())
        self.assertTrue((sliced.reports["created_at"] < cut_ts).all())

        # Any exchange completed at or after cutoff must not remain COMPLETED
        completed_after = sliced.exchanges["completed_at"].dropna()
        if len(completed_after):
            self.assertTrue((completed_after < cut_ts).all())

    def test_search_exact_typo_and_hard_filters(self) -> None:
        # Exact skill search
        res = self.search_pipe.search(SearchFilters(query="Python", skill_type="OFFER"))
        self.assertGreater(len(res["results"]), 0)
        self.assertTrue(any("Python" in r["matched_skill_names"] for r in res["results"][:5]))

        # Typo-tolerant search ("Pythn" -> Python)
        typo_res = self.search_pipe.search(SearchFilters(query="Pythn", skill_type="OFFER"))
        self.assertGreater(len(typo_res["results"]), 0)
        self.assertTrue(any("Python" in r["matched_skill_names"] for r in typo_res["results"][:5]))

        # Hard filters: category + min_rating + proficiency
        filt_res = self.search_pipe.search(
            SearchFilters(
                query="",
                skill_type="OFFER",
                category="Programming",
                min_proficiency="INTERMEDIATE",
                min_rating=3.0,
            )
        )
        for row in filt_res["results"]:
            self.assertGreaterEqual(row["average_rating"], 3.0)

        # Admin search_limit pagination
        small_limit = SystemSettings(search_limit=3)
        paged = self.search_pipe.search(SearchFilters(query="", skill_type="OFFER"), settings=small_limit)
        self.assertLessEqual(len(paged["results"]), 3)
        self.assertEqual(paged["limit"], 3)

    def test_popularity_and_own_ranking(self) -> None:
        guest = self.pop_pipe.for_you_guest()
        self.assertEqual(len(guest["users"]), 10)
        self.assertEqual(len(guest["skills"]), 5)

        own = self.pop_pipe.user_ranking(4)
        self.assertIsNotNone(own)
        self.assertGreaterEqual(own["rank"], 1)
        self.assertLessEqual(own["rank"], own["total_active_users"])
        self.assertIn("rating_component", own["components"])
        self.assertIn("exchange_component", own["components"])
        self.assertIn("activity_component", own["components"])

        # Changing SystemSetting weights changes popularity scores
        alt_settings = SystemSettings(rating_weight=0.9, exchange_weight=0.05, activity_weight=0.05)
        own_alt = self.pop_pipe.user_ranking(4, settings=alt_settings)
        self.assertNotEqual(own["score"], own_alt["score"])

    def test_recommendations_reasons_and_cold_start_fallback(self) -> None:
        # User 4 has active listings and should get personalized recommendations with reasons
        res = self.rec_pipe.recommend(4, limit=10)
        self.assertFalse(res["fallback"])
        self.assertGreater(len(res["users"]), 0)
        for u in res["users"]:
            self.assertTrue(isinstance(u["reason"], str) and len(u["reason"]) > 5)

        # User 1 (admin1) has no listings -> should fall back cleanly to popular users
        cold = self.rec_pipe.recommend(1, limit=5)
        self.assertTrue(cold["fallback"])
        self.assertEqual(len(cold["users"]), 5)
        self.assertNotIn(1, {u["user_id"] for u in cold["users"]})

    def test_training_regime_and_artifact_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = TrainingConfig(seed=302, eval_k=10)
            out = train_pipeline(self.snapshot, config=cfg, artifact_dir=tmpdir)
            report = out["report"]

            self.assertIn(report["selected_model"], ("heuristic", "logreg", "hgbdt"))
            self.assertIn("validation_metrics", report)
            self.assertIn("test_metrics", report)
            self.assertEqual(report["search_metrics"]["filter_violations"], 0)

            art_dir = Path(tmpdir)
            self.assertTrue((art_dir / "model.joblib").exists())
            self.assertTrue((art_dir / "metrics.json").exists())
            self.assertTrue((art_dir / "manifest.json").exists())

            manifest = json.loads((art_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["selected_model"], report["selected_model"])

            reloaded = load_trained_model(art_dir)
            pipe_a = RecommenderPipeline(self.snapshot, feature_store=self.store, model=out["model"], config=cfg)
            pipe_b = RecommenderPipeline(self.snapshot, feature_store=self.store, model=reloaded, config=cfg)
            self.assertEqual(pipe_a.recommend(4, limit=5), pipe_b.recommend(4, limit=5))

    def test_discovery_module_fr12_fr13(self) -> None:
        discovery = DiscoveryModule(self.snapshot, feature_store=self.store)

        # FR-12 skill catalog browse
        all_skills = discovery.browse_skills()
        self.assertEqual(len(all_skills), 15)
        prog_skills = discovery.browse_skills(category="Programming")
        self.assertTrue(len(prog_skills) >= 2)
        self.assertTrue(all(s["category"] == "Programming" for s in prog_skills))
        py_skills = discovery.browse_skills(query="pyth")
        self.assertEqual([s["skill_name"] for s in py_skills], ["Python"])

        # FR-12 user search via facade
        res = discovery.search_users(query="pythn", skill_type="OFFER", limit=5)
        self.assertGreater(len(res["results"]), 0)
        self.assertTrue(any("Python" in r["matched_skill_names"] for r in res["results"]))

        # FR-13 guest For You via facade
        fyp = discovery.guest_for_you()
        self.assertEqual(len(fyp["users"]), 10)
        self.assertEqual(len(fyp["skills"]), 5)

    def test_catalog_module_fr11_user_listings(self) -> None:
        cat = SkillCatalogModule(self.snapshot)

        # Create a new OFFER listing for user 4 on skill 1 (Guitar)
        created = cat.create_or_reactivate_listing(
            user_id=4, skill_id=1, skill_type="OFFER", proficiency="INTERMEDIATE", description="Acoustic basics"
        )
        self.assertFalse(created["reactivated"])
        lid = created["user_skill_id"]

        # Duplicate active listing must be rejected (409)
        with self.assertRaises(ConflictError):
            cat.create_or_reactivate_listing(user_id=4, skill_id=1, skill_type="OFFER", proficiency="ADVANCED")

        # Non-owner edit/delete must be forbidden (403)
        with self.assertRaises(ForbiddenError):
            cat.update_listing(user_id=5, user_skill_id=lid, proficiency="ADVANCED")

        # Owner can update proficiency and description
        updated = cat.update_listing(user_id=4, user_skill_id=lid, proficiency="ADVANCED", description="Fingerstyle")
        self.assertEqual(updated["proficiency"], "ADVANCED")
        self.assertEqual(updated["description"], "Fingerstyle")

        # Remove listing -> deactivated; re-adding reactivates the SAME user_skill_id (M3 Appendix #2)
        removed = cat.remove_listing(user_id=4, user_skill_id=lid)
        self.assertEqual(removed["action"], "deactivated")

        reactivated = cat.create_or_reactivate_listing(
            user_id=4, skill_id=1, skill_type="OFFER", proficiency="BEGINNER", description="Back again"
        )
        self.assertTrue(reactivated["reactivated"])
        self.assertEqual(reactivated["user_skill_id"], lid)

        # Referenced listing owned by user 4 cannot be hard-deleted
        ref_lids = self.snapshot.exchanges.loc[
            self.snapshot.exchanges["requester_id"] == 4, "requester_skill_id"
        ].tolist()
        if ref_lids:
            ref_removed = cat.remove_listing(user_id=4, user_skill_id=int(ref_lids[0]), hard_delete_if_unused=True)
            self.assertEqual(ref_removed["action"], "deactivated")

    def test_catalog_module_fr20_admin_skills(self) -> None:
        cat = SkillCatalogModule(self.snapshot)

        # Non-admin user (user_id=4, role=USER) is forbidden (403)
        with self.assertRaises(ForbiddenError):
            cat.create_skill(admin_id=4, skill_name="Rust", category="Programming")

        # Admin (user_id=1, role=ADMIN) creates a new skill
        created = cat.create_skill(admin_id=1, skill_name="Rust", category="Programming", description="Systems coding")
        sid = created["skill_id"]
        self.assertTrue(created["is_active"])

        # Duplicate skill name (case-insensitive) raises 409
        with self.assertRaises(ConflictError):
            cat.create_skill(admin_id=1, skill_name="rust", category="Programming")

        # Edit skill category and description
        edited = cat.update_skill(admin_id=1, skill_id=sid, category="Systems", description="Memory safety")
        self.assertEqual(edited["category"], "Systems")

        # Unreferenced skill can be physically deleted
        del_res = cat.delete_or_deactivate_skill(admin_id=1, skill_id=sid)
        self.assertEqual(del_res["action"], "deleted")

        # Skill used in UserSkill (skill_id=3, Python) must be deactivated, not deleted (IR-12 / FR-20)
        deact_res = cat.delete_or_deactivate_skill(admin_id=1, skill_id=3)
        self.assertEqual(deact_res["action"], "deactivated")
        self.assertFalse(deact_res["is_active"])

        # Users cannot create listings for a deactivated skill (404)
        with self.assertRaises(NotFoundError):
            cat.create_or_reactivate_listing(user_id=1, skill_id=3, skill_type="OFFER", proficiency="ADVANCED")

    def test_nfr02_latency_under_two_seconds(self) -> None:
        t0 = time.perf_counter()
        self.search_pipe.search(SearchFilters(query="Python", skill_type="OFFER"))
        self.rec_pipe.recommend(4, limit=10)
        self.pop_pipe.for_you_guest()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 2000.0)


if __name__ == "__main__":
    unittest.main()
