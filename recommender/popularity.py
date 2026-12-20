"""Popularity Leaderboard (FR-13) and User Own Ranking (FR-15) Pipeline."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import SystemSettings
from .data import PlatformSnapshot
from .features import UserFeatureStore


class PopularityPipeline:
    """Computes global popularity leaderboard, top offered skills, and own rank."""

    def __init__(
        self,
        snapshot: PlatformSnapshot,
        feature_store: Optional[UserFeatureStore] = None,
        min_reviews_for_rating: int = 3,
    ) -> None:
        self.snapshot = snapshot
        self.store = feature_store or UserFeatureStore(snapshot)
        self.min_reviews_for_rating = min_reviews_for_rating

    def leaderboard(
        self,
        settings: Optional[SystemSettings] = None,
        mode: str = "sql_parity",
    ) -> List[Dict[str, Any]]:
        """Rank all ACTIVE users by popularity score.

        Modes:
          - `sql_parity`: exact match with `queries.py` `POPULAR_USERS` formula.
          - `smoothed`: Bayesian-smoothed rating + exponential activity decay.
        """
        if mode not in ("sql_parity", "smoothed"):
            raise ValueError(f"Unsupported popularity mode {mode!r}")

        cfg = settings or self.snapshot.settings
        rows: List[Dict[str, Any]] = []
        for uid, u in self.store.users.items():
            if mode == "sql_parity":
                rating_norm = (u.raw_avg_rating / 5.0) if u.review_count >= self.min_reviews_for_rating else 0.0
                activity_norm = u.active_30d
            else:
                rating_norm = u.bayesian_rating / 5.0
                activity_norm = u.activity_decay

            exchange_norm = min(u.completed_exchanges / 10.0, 1.0)

            rating_comp = rating_norm * cfg.rating_weight
            exchange_comp = exchange_norm * cfg.exchange_weight
            activity_comp = activity_norm * cfg.activity_weight
            score = rating_comp + exchange_comp + activity_comp

            rows.append(
                {
                    "user_id": uid,
                    "username": u.username,
                    "full_name": u.full_name,
                    "average_rating": round(u.raw_avg_rating, 4),
                    "review_count": u.review_count,
                    "completed_count": u.completed_exchanges,
                    "score": round(float(score), 6),
                    "components": {
                        "rating_component": round(float(rating_comp), 6),
                        "exchange_component": round(float(exchange_comp), 6),
                        "activity_component": round(float(activity_comp), 6),
                    },
                }
            )

        rows.sort(key=lambda r: (-r["score"], r["user_id"]))
        for idx, row in enumerate(rows, start=1):
            row["rank"] = idx
        return rows

    def top_users(
        self,
        limit: int = 10,
        settings: Optional[SystemSettings] = None,
        mode: str = "sql_parity",
    ) -> List[Dict[str, Any]]:
        return self.leaderboard(settings=settings, mode=mode)[:limit]

    def top_offered_skills(self, limit: int = 5) -> List[Dict[str, Any]]:
        """Return top-N most-offered active skills by ACTIVE users (FR-13)."""
        counts: List[Dict[str, Any]] = []
        for sid, sname in self.store.skill_name.items():
            offers = len(self.store.skill_to_offer_users.get(sid, set()))
            if offers > 0:
                counts.append(
                    {
                        "skill_id": sid,
                        "skill_name": sname,
                        "category": self.store.skill_category[sid],
                        "offers": offers,
                    }
                )
        counts.sort(key=lambda r: (-r["offers"], r["skill_id"]))
        return counts[:limit]

    def for_you_guest(
        self,
        user_limit: int = 10,
        skill_limit: int = 5,
        settings: Optional[SystemSettings] = None,
        mode: str = "sql_parity",
    ) -> Dict[str, Any]:
        """FR-13 Guest For You payload: top popular users + top offered skills."""
        return {
            "users": self.top_users(limit=user_limit, settings=settings, mode=mode),
            "skills": self.top_offered_skills(limit=skill_limit),
        }

    def user_ranking(
        self,
        user_id: int,
        settings: Optional[SystemSettings] = None,
        mode: str = "sql_parity",
    ) -> Optional[Dict[str, Any]]:
        """FR-15: Return the user's own popularity score, components, rank, and percentile."""
        board = self.leaderboard(settings=settings, mode=mode)
        total = len(board)
        for row in board:
            if row["user_id"] == user_id:
                percentile = round(100.0 * (total - row["rank"] + 1) / max(1, total), 2)
                return {
                    **row,
                    "total_active_users": total,
                    "percentile": percentile,
                }
        return None
