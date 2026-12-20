"""Unified FR-12 (Search & Catalog Browse) and FR-13 (Guest Popularity / For You) module.

Provides:
  - `DiscoveryModule`: self-contained service facade combining `SearchPipeline` (FR-12)
    and `PopularityPipeline` (FR-13) over a shared `UserFeatureStore`.
  - `create_discovery_blueprint(discovery)`: optional standalone Flask Blueprint factory
    exposing `/api/v2/search`, `/api/v2/skills`, and `/api/v2/popular` for future
    backend wiring without modifying `app.py`.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import SearchFilters, SystemSettings
from .data import DataLoader, PlatformSnapshot
from .features import UserFeatureStore
from .popularity import PopularityPipeline
from .search import SearchPipeline


class DiscoveryModule:
    """Standalone facade for FR-12 (Search & Skill Browse) and FR-13 (Guest For You)."""

    def __init__(
        self,
        snapshot: PlatformSnapshot,
        feature_store: Optional[UserFeatureStore] = None,
        min_reviews_for_rating: int = 3,
    ) -> None:
        self.snapshot = snapshot
        self.store = feature_store or UserFeatureStore(snapshot)
        self.search_pipeline = SearchPipeline(snapshot, feature_store=self.store)
        self.popularity_pipeline = PopularityPipeline(
            snapshot,
            feature_store=self.store,
            min_reviews_for_rating=min_reviews_for_rating,
        )

    @classmethod
    def from_csv(cls, data_dir: str = "data") -> "DiscoveryModule":
        return cls(DataLoader.from_csv(data_dir))

    @classmethod
    def from_synthetic(cls, scale: str = "small", seed: int = 302) -> "DiscoveryModule":
        return cls(DataLoader.from_synthetic(scale=scale, seed=seed))

    # --- FR-12: User Search & Skill Catalog Browse ---
    def search_users(
        self,
        query: str = "",
        skill_type: str = "OFFER",
        category: str = "",
        min_proficiency: str = "",
        min_rating: float = 0.0,
        page: int = 1,
        limit: Optional[int] = None,
        settings: Optional[SystemSettings] = None,
    ) -> Dict[str, Any]:
        filters = SearchFilters(
            query=query,
            skill_type=skill_type,
            category=category,
            min_proficiency=min_proficiency,
            min_rating=min_rating,
            page=page,
            limit=limit,
        )
        return self.search_pipeline.search(filters, settings=settings)

    def browse_skills(self, query: str = "", category: str = "") -> List[Dict[str, Any]]:
        return self.search_pipeline.browse_skills(query=query, category=category)

    # --- FR-13: Guest For You / Popularity ---
    def guest_for_you(
        self,
        user_limit: int = 10,
        skill_limit: int = 5,
        mode: str = "sql_parity",
        settings: Optional[SystemSettings] = None,
    ) -> Dict[str, Any]:
        return self.popularity_pipeline.for_you_guest(
            user_limit=user_limit,
            skill_limit=skill_limit,
            settings=settings,
            mode=mode,
        )

    def popular_users(
        self,
        limit: int = 10,
        mode: str = "sql_parity",
        settings: Optional[SystemSettings] = None,
    ) -> List[Dict[str, Any]]:
        return self.popularity_pipeline.top_users(limit=limit, settings=settings, mode=mode)

    def top_offered_skills(self, limit: int = 5) -> List[Dict[str, Any]]:
        return self.popularity_pipeline.top_offered_skills(limit=limit)


def create_discovery_blueprint(discovery: DiscoveryModule, url_prefix: str = "/api/discovery"):
    """Optional standalone Flask Blueprint for FR-12 & FR-13 (not registered in app.py)."""
    from flask import Blueprint, abort, jsonify, request  # type: ignore

    bp = Blueprint("discovery", __name__, url_prefix=url_prefix)

    @bp.get("/search")
    def search_route():
        try:
            min_rating = float(request.args.get("min_rating", "0"))
            page = int(request.args.get("page", "1"))
            limit_raw = request.args.get("limit")
            limit = int(limit_raw) if limit_raw is not None else None
            payload = discovery.search_users(
                query=request.args.get("q", "")[:100],
                skill_type=request.args.get("type", "OFFER"),
                category=request.args.get("category", "")[:80],
                min_proficiency=request.args.get("proficiency", ""),
                min_rating=min_rating,
                page=page,
                limit=limit,
            )
        except ValueError as exc:
            abort(400, str(exc))
        return jsonify(payload)

    @bp.get("/skills")
    def skills_route():
        q = request.args.get("q", "")[:100]
        category = request.args.get("category", "")[:80]
        return jsonify(discovery.browse_skills(query=q, category=category))

    @bp.get("/popular")
    def popular_route():
        mode = request.args.get("mode", "sql_parity")
        if mode not in ("sql_parity", "smoothed"):
            abort(400, "Invalid popularity mode.")
        return jsonify(discovery.guest_for_you(mode=mode))

    return bp
