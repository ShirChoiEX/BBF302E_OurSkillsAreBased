"""Standalone CLI for training, evaluating, serving, and benchmarking the module.

Examples:
  python3 -m recommender.cli train --source synthetic --scale medium --out recommender/artifacts
  python3 -m recommender.cli search --source csv --q "python" --type OFFER
  python3 -m recommender.cli recommend --source csv --user-id 4 --artifact-dir recommender/artifacts
  python3 -m recommender.cli popular --source csv
  python3 -m recommender.cli rank --source csv --user-id 4
  python3 -m recommender.cli benchmark --scales small medium large
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

from .config import SearchFilters, TrainingConfig
from .data import DataLoader, PlatformSnapshot
from .evaluation import benchmark_latency
from .popularity import PopularityPipeline
from .recommender import RecommenderPipeline
from .search import SearchPipeline
from .training import load_trained_model, train_pipeline


def _load_snapshot(args: argparse.Namespace) -> PlatformSnapshot:
    source = getattr(args, "source", "csv")
    if source == "csv":
        return DataLoader.from_csv(getattr(args, "data_dir", "data"))
    if source == "synthetic":
        return DataLoader.from_synthetic(scale=getattr(args, "scale", "medium"), seed=getattr(args, "seed", 302))
    if source == "mysql":
        return DataLoader.from_mysql()
    raise ValueError(f"Unsupported data source: {source}")


def _maybe_load_model(artifact_dir: Optional[str]):
    if not artifact_dir:
        return None
    p = Path(artifact_dir) / "model.joblib"
    if p.exists():
        return load_trained_model(artifact_dir)
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m recommender.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def _add_source_args(p: argparse.ArgumentParser, default_source: str = "csv") -> None:
        p.add_argument("--source", choices=("csv", "synthetic", "mysql"), default=default_source)
        p.add_argument("--data-dir", default="data")
        p.add_argument("--scale", choices=("small", "medium", "large", "xlarge"), default="medium")
        p.add_argument("--seed", type=int, default=302)

    # train
    p_train = sub.add_parser("train", help="Run temporal training, model comparison, and save artifacts.")
    _add_source_args(p_train, default_source="synthetic")
    p_train.add_argument("--out", default="recommender/artifacts")
    p_train.add_argument("--beta", type=float, default=0.35, help="Admin SystemSetting blend weight [0, 1].")

    # search
    p_search = sub.add_parser("search", help="Run FR-12 hybrid user search.")
    _add_source_args(p_search, default_source="csv")
    p_search.add_argument("--q", default="", help="Search keyword.")
    p_search.add_argument("--type", dest="skill_type", choices=("OFFER", "LEARN"), default="OFFER")
    p_search.add_argument("--category", default="")
    p_search.add_argument("--proficiency", default="", choices=("", "BEGINNER", "INTERMEDIATE", "ADVANCED"))
    p_search.add_argument("--min-rating", type=float, default=0.0)
    p_search.add_argument("--page", type=int, default=1)
    p_search.add_argument("--limit", type=int, default=None)

    # recommend
    p_rec = sub.add_parser("recommend", help="Run FR-14 personalized user recommendations.")
    _add_source_args(p_rec, default_source="csv")
    p_rec.add_argument("--user-id", type=int, required=True)
    p_rec.add_argument("--limit", type=int, default=None)
    p_rec.add_argument("--artifact-dir", default="recommender/artifacts")

    # popular
    p_pop = sub.add_parser("popular", help="Run FR-13 guest For You popularity leaderboard.")
    _add_source_args(p_pop, default_source="csv")
    p_pop.add_argument("--mode", choices=("sql_parity", "smoothed"), default="sql_parity")
    p_pop.add_argument("--limit", type=int, default=10)

    # rank
    p_rank = sub.add_parser("rank", help="Run FR-15 own popularity score and rank.")
    _add_source_args(p_rank, default_source="csv")
    p_rank.add_argument("--user-id", type=int, required=True)
    p_rank.add_argument("--mode", choices=("sql_parity", "smoothed"), default="sql_parity")

    # benchmark
    p_bench = sub.add_parser("benchmark", help="Measure NFR-02 query latency across dataset scales.")
    p_bench.add_argument("--scales", nargs="+", default=["small", "medium", "large"])
    p_bench.add_argument("--seed", type=int, default=302)
    p_bench.add_argument("--n-queries", type=int, default=25)
    p_bench.add_argument("--artifact-dir", default="recommender/artifacts")

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "train":
        snap = _load_snapshot(args)
        cfg = TrainingConfig(seed=args.seed, admin_blend_beta=args.beta)
        result = train_pipeline(snap, config=cfg, artifact_dir=args.out)
        print(json.dumps(result["report"], indent=2))
        return 0

    if args.command == "search":
        snap = _load_snapshot(args)
        pipe = SearchPipeline(snap)
        filters = SearchFilters(
            query=args.q,
            skill_type=args.skill_type,
            category=args.category,
            min_proficiency=args.proficiency,
            min_rating=args.min_rating,
            page=args.page,
            limit=args.limit,
        )
        print(json.dumps(pipe.search(filters), indent=2))
        return 0

    if args.command == "recommend":
        snap = _load_snapshot(args)
        model = _maybe_load_model(args.artifact_dir)
        pipe = RecommenderPipeline(snap, model=model)
        print(json.dumps(pipe.recommend(args.user_id, limit=args.limit), indent=2))
        return 0

    if args.command == "popular":
        snap = _load_snapshot(args)
        pipe = PopularityPipeline(snap)
        print(json.dumps(pipe.for_you_guest(user_limit=args.limit, mode=args.mode), indent=2))
        return 0

    if args.command == "rank":
        snap = _load_snapshot(args)
        pipe = PopularityPipeline(snap)
        res = pipe.user_ranking(args.user_id, mode=args.mode)
        if res is None:
            print(json.dumps({"error": f"Active user {args.user_id} not found."}), file=sys.stderr)
            return 1
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "benchmark":
        model = _maybe_load_model(args.artifact_dir)
        rep = benchmark_latency(scales=args.scales, seed=args.seed, n_queries=args.n_queries, model=model)
        print(json.dumps(rep, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
