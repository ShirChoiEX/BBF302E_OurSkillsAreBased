"""Configuration dataclasses and validation rules for the recommender & search module.

Matches the Skill Exchange Platform schema (SystemSetting CHECK constraints,
proficiency ordering, and FR-12..FR-16 semantics) without touching backend code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

PROFICIENCY_ORDER: Dict[str, int] = {
    "BEGINNER": 1,
    "INTERMEDIATE": 2,
    "ADVANCED": 3,
}

VALID_SKILL_TYPES = ("OFFER", "LEARN")


@dataclass(frozen=True)
class SystemSettings:
    """Admin-tunable weights and limits mirroring the `SystemSetting` table."""

    rating_weight: float = 0.35
    exchange_weight: float = 0.25
    skill_match_weight: float = 0.25
    activity_weight: float = 0.15
    search_limit: int = 20
    recommendation_limit: int = 10

    def __post_init__(self) -> None:
        for name in ("rating_weight", "exchange_weight", "skill_match_weight", "activity_weight"):
            val = getattr(self, name)
            if not (0.0 <= float(val) <= 1.0):
                raise ValueError(f"{name} must be in [0, 1], got {val}")
        for name in ("search_limit", "recommendation_limit"):
            val = getattr(self, name)
            if not isinstance(val, int) or isinstance(val, bool) or not (1 <= val <= 100):
                raise ValueError(f"{name} must be an integer in [1, 100], got {val}")

    @classmethod
    def from_mapping(cls, mapping: Dict[str, float]) -> "SystemSettings":
        return cls(
            rating_weight=float(mapping.get("rating_weight", 0.35)),
            exchange_weight=float(mapping.get("exchange_weight", 0.25)),
            skill_match_weight=float(mapping.get("skill_match_weight", 0.25)),
            activity_weight=float(mapping.get("activity_weight", 0.15)),
            search_limit=int(round(float(mapping.get("search_limit", 20)))),
            recommendation_limit=int(round(float(mapping.get("recommendation_limit", 10)))),
        )

    def to_dict(self) -> Dict[str, float]:
        return {
            "rating_weight": self.rating_weight,
            "exchange_weight": self.exchange_weight,
            "skill_match_weight": self.skill_match_weight,
            "activity_weight": self.activity_weight,
            "search_limit": self.search_limit,
            "recommendation_limit": self.recommendation_limit,
        }


@dataclass(frozen=True)
class SearchFilters:
    """Validated query parameters for FR-12 user search."""

    query: str = ""
    skill_type: str = "OFFER"
    category: str = ""
    min_proficiency: str = ""
    min_rating: float = 0.0
    page: int = 1
    limit: Optional[int] = None

    def __post_init__(self) -> None:
        if self.skill_type not in VALID_SKILL_TYPES:
            raise ValueError(f"skill_type must be one of {VALID_SKILL_TYPES}, got {self.skill_type!r}")
        if self.min_proficiency and self.min_proficiency not in PROFICIENCY_ORDER:
            raise ValueError(
                f"min_proficiency must be empty or one of {tuple(PROFICIENCY_ORDER)}, got {self.min_proficiency!r}"
            )
        if not (0.0 <= float(self.min_rating) <= 5.0):
            raise ValueError(f"min_rating must be in [0, 5], got {self.min_rating}")
        if self.page < 1:
            raise ValueError(f"page must be >= 1, got {self.page}")
        if self.limit is not None and not (1 <= self.limit <= 100):
            raise ValueError(f"limit must be in [1, 100], got {self.limit}")


@dataclass(frozen=True)
class TrainingConfig:
    """Hyperparameters and split settings for the offline training regime."""

    seed: int = 302
    train_quantile: float = 0.70
    val_quantile: float = 0.85
    negatives_per_positive: int = 5
    hard_negative_ratio: float = 0.50
    cf_components: int = 24
    bayesian_prior_m: float = 3.0
    activity_half_life_days: float = 30.0
    admin_blend_beta: float = 0.35
    candidate_pool_size: int = 100
    eval_k: int = 10
    max_eval_users: int = 250
    model_candidates: tuple[str, ...] = ("heuristic", "logreg", "hgbdt")
    feature_names: tuple[str, ...] = field(
        default=(
            "offered_matches",
            "wanted_matches",
            "is_mutual_match",
            "total_skill_matches",
            "learn_coverage",
            "offer_coverage",
            "category_complementarity",
            "proficiency_fit",
            "skill_profile_cosine",
            "cf_user_dot",
            "skill_cooccurrence_score",
            "bayesian_rating",
            "raw_avg_rating",
            "log_review_count",
            "log_completed_exchanges",
            "completion_rate",
            "activity_decay",
            "active_30d",
            "report_penalty",
        )
    )
