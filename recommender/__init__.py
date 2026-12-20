"""Standalone Recommender and Search Pipeline module for Skill Exchange Platform."""
from .catalog import (
    CatalogError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    SkillCatalogModule,
    ValidationError,
    create_catalog_blueprint,
)
from .config import PROFICIENCY_ORDER, SearchFilters, SystemSettings, TrainingConfig
from .data import DataLoader, PlatformSnapshot
from .discovery import DiscoveryModule, create_discovery_blueprint
from .evaluation import benchmark_latency, evaluate_ranker_on_ground_truth, evaluate_search_pipeline
from .features import UserFeatureStore
from .popularity import PopularityPipeline
from .recommender import HeuristicRanker, RecommenderPipeline, SklearnProbRanker
from .search import SearchPipeline
from .training import load_trained_model, train_pipeline

__all__ = [
    "CatalogError",
    "ConflictError",
    "DataLoader",
    "DiscoveryModule",
    "ForbiddenError",
    "HeuristicRanker",
    "NotFoundError",
    "PROFICIENCY_ORDER",
    "PlatformSnapshot",
    "PopularityPipeline",
    "RecommenderPipeline",
    "SearchFilters",
    "SearchPipeline",
    "SkillCatalogModule",
    "SklearnProbRanker",
    "SystemSettings",
    "TrainingConfig",
    "UserFeatureStore",
    "ValidationError",
    "benchmark_latency",
    "create_catalog_blueprint",
    "create_discovery_blueprint",
    "evaluate_ranker_on_ground_truth",
    "evaluate_search_pipeline",
    "load_trained_model",
    "train_pipeline",
]
