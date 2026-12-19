"""Unit and integration tests for the standalone recommender & search module."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

import pandas as pd

from recommender import (
    DataLoader,
    PlatformSnapshot,
    PopularityPipeline,
    RecommenderPipeline,
    SearchFilters,
    SearchPipeline,
    SystemSettings,
    TrainingConfig,
    UserFeatureStore,
    load_trained_model,
    train_pipeline,
)


class TestRecommenderAndSearchModule(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo_root = Path(__file__).resolve().parent.parent.parent
        cls.snapshot = DataLoader.from_csv(cls.repo_root / "data")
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

    def test_nfr02_latency_under_two_seconds(self) -> None:
        t0 = time.perf_counter()
        self.search_pipe.search(SearchFilters(query="Python", skill_type="OFFER"))
        self.rec_pipe.recommend(4, limit=10)
        self.pop_pipe.for_you_guest()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(elapsed_ms, 2000.0)


if __name__ == "__main__":
    unittest.main()
