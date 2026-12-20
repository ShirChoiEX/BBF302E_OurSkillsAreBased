"""Personalized Two-Stage Recommender Pipeline (FR-14) with Admin Blending (FR-16)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Protocol, Sequence, Set, Tuple

import numpy as np

from .config import SystemSettings, TrainingConfig
from .data import PlatformSnapshot
from .features import UserFeatureStore
from .popularity import PopularityPipeline


class RankerModel(Protocol):
    """Protocol implemented by heuristic and trained ML rankers."""

    name: str

    def predict_scores(self, X: np.ndarray) -> np.ndarray:
        ...


class HeuristicRanker:
    """SQL-parity heuristic baseline (matches queries.py RECOMMENDATIONS ordering)."""

    name = "heuristic"

    def predict_scores(self, X: np.ndarray) -> np.ndarray:
        if len(X) == 0:
            return np.zeros(0, dtype=np.float32)
        raw = UserFeatureStore.sql_heuristic_score(X)
        # Smooth monotonic normalization to [0, 1] for blending comparability
        return (raw / (raw + 25.0)).astype(np.float32)


class SklearnProbRanker:
    """Wrapper around a fitted scikit-learn binary classifier exposing predict_proba."""

    def __init__(self, name: str, estimator: Any, feature_names: Tuple[str, ...]) -> None:
        self.name = name
        self.estimator = estimator
        self.feature_names = feature_names

    def predict_scores(self, X: np.ndarray) -> np.ndarray:
        if len(X) == 0:
            return np.zeros(0, dtype=np.float32)
        probs = self.estimator.predict_proba(X)
        if probs.shape[1] == 1:
            return np.zeros(len(X), dtype=np.float32)
        return probs[:, 1].astype(np.float32)


class RecommenderPipeline:
    """FR-14 Retrieve -> Rank -> Explain personalized user recommender."""

    def __init__(
        self,
        snapshot: PlatformSnapshot,
        feature_store: Optional[UserFeatureStore] = None,
        model: Optional[RankerModel] = None,
        config: Optional[TrainingConfig] = None,
    ) -> None:
        self.snapshot = snapshot
        self.config = config or TrainingConfig()
        self.store = feature_store or UserFeatureStore(snapshot, config=self.config)
        self.popularity = PopularityPipeline(snapshot, feature_store=self.store)
        self.model: RankerModel = model or HeuristicRanker()

    def _excluded_ids(self, viewer_id: int) -> Set[int]:
        excluded = {viewer_id}
        excluded.update(self.store.blocked_partners.get(viewer_id, set()))
        return excluded

    def generate_candidates(
        self,
        viewer_id: int,
        pool_size: Optional[int] = None,
    ) -> Tuple[List[int], bool]:
        """Retrieve candidate active users.

        Returns `(candidate_ids, is_fallback)`.
        """
        max_pool = pool_size or self.config.candidate_pool_size
        excluded = self._excluded_ids(viewer_id)
        viewer = self.store.users.get(viewer_id)

        if viewer is None:
            return [], True

        # Source 1: Exact directional skill matches (mutual and one-way)
        exact_matches: Set[int] = set()
        for sid in viewer.learn_skills:
            exact_matches.update(self.store.skill_to_offer_users.get(sid, set()))
        for sid in viewer.offer_skills:
            exact_matches.update(self.store.skill_to_learn_users.get(sid, set()))
        exact_matches -= excluded

        # Source 2: Category-complementary users
        category_matches: Set[int] = set()
        for cat in viewer.learn_categories:
            category_matches.update(self.store.category_to_offer_users.get(cat, set()))
        category_matches -= excluded
        category_matches -= exact_matches

        # Source 3: Collaborative filtering & skill co-occurrence neighbors
        cf_neighbors: List[int] = []
        if viewer_id in self.store.uid_to_idx and len(self.store.active_user_ids) > 1:
            u_idx = self.store.uid_to_idx[viewer_id]
            cf_scores = self.store.cf_user_vecs @ self.store.cf_user_vecs[u_idx]
            cooc_scores = self.store.offer_cooc_vecs @ self.store.learn_cooc_vecs[u_idx]
            combined = 0.5 * cf_scores + 0.5 * cooc_scores
            top_k = min(max_pool, len(combined))
            if top_k > 0:
                top_indices = np.argpartition(combined, -top_k)[-top_k:]
                top_indices = top_indices[np.argsort(-combined[top_indices])]
                for idx in top_indices:
                    if combined[idx] <= 0.05:
                        break
                    cid = self.store.active_user_ids[int(idx)]
                    if cid not in excluded and cid not in exact_matches and cid not in category_matches:
                        cf_neighbors.append(cid)

        # Combine prioritized candidate sources
        candidates: List[int] = []
        seen: Set[int] = set()
        for group in (sorted(exact_matches), sorted(category_matches), cf_neighbors):
            for cid in group:
                if cid not in seen:
                    seen.add(cid)
                    candidates.append(cid)
                    if len(candidates) >= max_pool:
                        break
            if len(candidates) >= max_pool:
                break

        if not candidates:
            # Cold-start / no-match fallback to popular active users (FR-14)
            pop_users = [
                row["user_id"]
                for row in self.popularity.leaderboard()
                if row["user_id"] not in excluded
            ]
            return pop_users[:max_pool], True

        return candidates, False

    def _build_reason(
        self,
        viewer_id: int,
        candidate_id: int,
        is_fallback: bool,
    ) -> str:
        if is_fallback:
            return "Popular active user shown because no skill matches were found."

        offered, wanted = self.store.match_details(viewer_id, candidate_id)
        cand = self.store.users[candidate_id]

        if offered and wanted:
            off_str = ", ".join(offered[:2])
            want_str = ", ".join(wanted[:2])
            return f"Mutual match: offers {off_str}, wants {want_str}."
        if offered:
            off_str = ", ".join(offered[:2])
            if cand.review_count > 0:
                return f"Offers {off_str} ({cand.raw_avg_rating:.1f}★ across {cand.review_count} reviews)."
            return f"Offers {off_str} that you want to learn."
        if wanted:
            want_str = ", ".join(wanted[:2])
            return f"Wants to learn {want_str} that you offer."

        viewer = self.store.users[viewer_id]
        shared_cats = sorted(viewer.learn_categories & cand.offer_categories)
        if shared_cats:
            return f"Active mentor in {', '.join(shared_cats[:2])}."
        return "Recommended based on similar exchange preferences and strong reputation."

    def score_candidates(
        self,
        viewer_id: int,
        candidate_ids: Sequence[int],
        settings: Optional[SystemSettings] = None,
        admin_blend_beta: Optional[float] = None,
    ) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return `(final_scores, model_scores, admin_scores, X)` for a list of candidates."""
        cfg = settings or self.snapshot.settings
        beta = self.config.admin_blend_beta if admin_blend_beta is None else float(admin_blend_beta)
        X = self.store.extract_pair_features(viewer_id, candidate_ids)
        if len(X) == 0:
            empty = np.zeros(0, dtype=np.float32)
            return empty, empty, empty, X

        model_scores = self.model.predict_scores(X)
        admin_scores = self.store.admin_weighted_score(X, cfg)
        # Blend learned score with admin-tunable SystemSetting score, preserving mutual-match preference
        final_scores = (1.0 - beta) * model_scores + beta * admin_scores + 0.05 * X[:, 2]
        return final_scores.astype(np.float32), model_scores, admin_scores, X

    def recommend(
        self,
        viewer_id: int,
        limit: Optional[int] = None,
        settings: Optional[SystemSettings] = None,
        admin_blend_beta: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Return up to `limit` personalized recommendations for `viewer_id`."""
        cfg = settings or self.snapshot.settings
        out_limit = min(limit, 100) if limit is not None else cfg.recommendation_limit

        if viewer_id not in self.store.users:
            return {
                "viewer_id": viewer_id,
                "model": self.model.name,
                "fallback": True,
                "users": [],
            }

        candidates, is_fallback = self.generate_candidates(viewer_id)
        if not candidates:
            return {
                "viewer_id": viewer_id,
                "model": self.model.name,
                "fallback": True,
                "users": [],
            }

        if is_fallback:
            # Rank strictly by popularity when falling back
            pop_map = {r["user_id"]: r for r in self.popularity.leaderboard(settings=cfg)}
            results = []
            for cid in candidates[:out_limit]:
                pop_row = pop_map[cid]
                results.append(
                    {
                        "user_id": cid,
                        "username": pop_row["username"],
                        "full_name": pop_row["full_name"],
                        "offered_matches": 0,
                        "wanted_matches": 0,
                        "is_mutual_match": False,
                        "average_rating": pop_row["average_rating"],
                        "review_count": pop_row["review_count"],
                        "score": pop_row["score"],
                        "reason": self._build_reason(viewer_id, cid, is_fallback=True),
                    }
                )
            return {
                "viewer_id": viewer_id,
                "model": self.model.name,
                "fallback": True,
                "users": results,
            }

        final_scores, model_scores, admin_scores, X = self.score_candidates(
            viewer_id, candidates, settings=cfg, admin_blend_beta=admin_blend_beta
        )
        order = np.lexsort((np.array(candidates, dtype=np.int64), -final_scores))

        results: List[Dict[str, Any]] = []
        for idx in order[:out_limit]:
            i = int(idx)
            cid = candidates[i]
            cand = self.store.users[cid]
            offered, wanted = self.store.match_details(viewer_id, cid)
            results.append(
                {
                    "user_id": cid,
                    "username": cand.username,
                    "full_name": cand.full_name,
                    "offered_matches": int(X[i, 0]),
                    "wanted_matches": int(X[i, 1]),
                    "is_mutual_match": bool(X[i, 2] > 0.5),
                    "matched_offered_skills": offered,
                    "matched_wanted_skills": wanted,
                    "average_rating": round(cand.raw_avg_rating, 4),
                    "review_count": cand.review_count,
                    "score": round(float(final_scores[i]), 6),
                    "score_breakdown": {
                        "model_score": round(float(model_scores[i]), 6),
                        "admin_score": round(float(admin_scores[i]), 6),
                    },
                    "reason": self._build_reason(viewer_id, cid, is_fallback=False),
                }
            )

        return {
            "viewer_id": viewer_id,
            "model": self.model.name,
            "fallback": False,
            "users": results,
        }
