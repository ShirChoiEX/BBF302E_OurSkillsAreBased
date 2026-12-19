"""Offline ranking metrics, search evaluation suite, and NFR-02 latency benchmarks."""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Sequence

import numpy as np

from .config import SearchFilters, TrainingConfig
from .data import DataLoader, PlatformSnapshot
from .features import UserFeatureStore
from .popularity import PopularityPipeline
from .recommender import RankerModel, RecommenderPipeline
from .search import SearchPipeline


def ndcg_at_k(relevances: Sequence[float], k: int = 10) -> float:
    rel = np.asarray(relevances[:k], dtype=np.float64)
    if len(rel) == 0 or rel.sum() <= 0:
        return 0.0
    discounts = 1.0 / np.log2(np.arange(2, len(rel) + 2))
    dcg = float(np.sum((2.0**rel - 1.0) * discounts))
    ideal = np.sort(np.asarray(relevances, dtype=np.float64))[::-1][:k]
    idcg = float(np.sum((2.0**ideal - 1.0) * discounts[: len(ideal)]))
    return dcg / idcg if idcg > 0 else 0.0


def recall_at_k(relevances: Sequence[float], total_positives: int, k: int = 10) -> float:
    if total_positives <= 0:
        return 0.0
    hits = sum(1 for r in relevances[:k] if r > 0)
    return hits / float(total_positives)


def average_precision_at_k(relevances: Sequence[float], total_positives: int, k: int = 10) -> float:
    if total_positives <= 0:
        return 0.0
    score = 0.0
    hits = 0
    for idx, r in enumerate(relevances[:k], start=1):
        if r > 0:
            hits += 1
            score += hits / float(idx)
    return score / float(min(total_positives, k))


def reciprocal_rank(relevances: Sequence[float], k: int = 10) -> float:
    for idx, r in enumerate(relevances[:k], start=1):
        if r > 0:
            return 1.0 / float(idx)
    return 0.0


def evaluate_ranker_on_ground_truth(
    history_snapshot: PlatformSnapshot,
    feature_store: UserFeatureStore,
    model: RankerModel,
    ground_truth: Dict[int, Dict[int, float]],
    config: TrainingConfig,
    admin_blend_beta: float = 0.35,
) -> Dict[str, float]:
    """Evaluate a ranker against held-out future user-pair ground truth.

    `ground_truth`: `{viewer_id: {candidate_id: graded_relevance}}` where `graded_relevance > 0`.
    Ranks all eligible active users (excluding self & already-blocked partners) for each viewer.
    """
    pipe = RecommenderPipeline(history_snapshot, feature_store=feature_store, model=model, config=config)
    k = config.eval_k

    eval_users = [
        uid for uid, rel_map in ground_truth.items() if uid in feature_store.users and any(v > 0 for v in rel_map.values())
    ]
    if len(eval_users) > config.max_eval_users:
        rng = np.random.default_rng(config.seed)
        eval_users = rng.choice(eval_users, size=config.max_eval_users, replace=False).tolist()

    if not eval_users:
        return {
            f"ndcg@{k}": 0.0,
            f"recall@{k}": 0.0,
            f"map@{k}": 0.0,
            "mrr": 0.0,
            f"hit_rate@{k}": 0.0,
            f"coverage@{k}": 0.0,
            "evaluated_users": 0,
        }

    ndcgs, recalls, aps, mrrs, hits = [], [], [], [], []
    recommended_unique = set()

    for uid in eval_users:
        rel_map = ground_truth[uid]
        excluded = {uid} | feature_store.blocked_partners.get(uid, set())
        # Evaluate over all eligible active users present in history snapshot
        pool = [cid for cid in feature_store.active_user_ids if cid not in excluded]
        # Keep only ground-truth targets that existed in the historical candidate pool
        valid_positives = {cid: rel for cid, rel in rel_map.items() if cid in feature_store.users and cid not in excluded and rel > 0}
        if not valid_positives or not pool:
            continue

        scores, _, _, _ = pipe.score_candidates(
            uid, pool, settings=history_snapshot.settings, admin_blend_beta=admin_blend_beta
        )
        order = np.lexsort((np.array(pool, dtype=np.int64), -scores))
        ranked_ids = [pool[int(i)] for i in order]
        ranked_rels = [valid_positives.get(cid, 0.0) for cid in ranked_ids]

        ndcgs.append(ndcg_at_k(ranked_rels, k=k))
        recalls.append(recall_at_k(ranked_rels, len(valid_positives), k=k))
        aps.append(average_precision_at_k(ranked_rels, len(valid_positives), k=k))
        mrrs.append(reciprocal_rank(ranked_rels, k=k))
        hits.append(1.0 if any(r > 0 for r in ranked_rels[:k]) else 0.0)
        recommended_unique.update(ranked_ids[:k])

    n_eval = len(ndcgs)
    total_active = max(1, len(feature_store.active_user_ids))
    return {
        f"ndcg@{k}": round(float(np.mean(ndcgs)) if n_eval else 0.0, 4),
        f"recall@{k}": round(float(np.mean(recalls)) if n_eval else 0.0, 4),
        f"map@{k}": round(float(np.mean(aps)) if n_eval else 0.0, 4),
        "mrr": round(float(np.mean(mrrs)) if n_eval else 0.0, 4),
        f"hit_rate@{k}": round(float(np.mean(hits)) if n_eval else 0.0, 4),
        f"coverage@{k}": round(len(recommended_unique) / float(total_active), 4),
        "evaluated_users": n_eval,
    }


def _introduce_typo(word: str) -> str:
    if len(word) <= 4:
        return word
    # Drop one interior character (e.g. "Python" -> "Pythn", "Guitar" -> "Guitr")
    mid = len(word) // 2
    return word[:mid] + word[mid + 1 :]


def evaluate_search_pipeline(snapshot: PlatformSnapshot, search_pipe: SearchPipeline) -> Dict[str, Any]:
    """Run an automated search quality & filter-compliance benchmark."""
    store = search_pipe.store
    active_skills = [
        (sid, store.skill_name[sid], store.skill_category[sid])
        for sid in sorted(store.active_skill_ids)
        if store.skill_to_offer_users.get(sid)
    ][:20]

    exact_mrrs: List[float] = []
    typo_hits: List[float] = []
    filter_violations = 0
    total_queries = 0

    for sid, sname, scat in active_skills:
        expected_users = store.skill_to_offer_users.get(sid, set())

        # 1. Exact skill name query
        res = search_pipe.search(SearchFilters(query=sname, skill_type="OFFER"))
        total_queries += 1
        rels = [1.0 if r["user_id"] in expected_users else 0.0 for r in res["results"]]
        exact_mrrs.append(reciprocal_rank(rels, k=10))

        # 2. Typo-tolerance query
        typo_q = _introduce_typo(sname.split()[0])
        if typo_q != sname.split()[0]:
            res_typo = search_pipe.search(SearchFilters(query=typo_q, skill_type="OFFER"))
            total_queries += 1
            typo_hits.append(1.0 if any(r["user_id"] in expected_users for r in res_typo["results"][:10]) else 0.0)

        # 3. Hard filter compliance (category + min_rating)
        res_filt = search_pipe.search(SearchFilters(query="", skill_type="OFFER", category=scat, min_rating=3.0))
        total_queries += 1
        for r in res_filt["results"]:
            if r["average_rating"] < 3.0 or r["user_id"] not in store.users:
                filter_violations += 1

    return {
        "queries_evaluated": total_queries,
        "exact_skill_mrr@10": round(float(np.mean(exact_mrrs)) if exact_mrrs else 0.0, 4),
        "typo_hit_rate@10": round(float(np.mean(typo_hits)) if typo_hits else 0.0, 4),
        "filter_violations": filter_violations,
    }


def benchmark_latency(
    scales: Sequence[str] = ("small", "medium", "large"),
    seed: int = 302,
    n_queries: int = 25,
    model: RankerModel | None = None,
) -> Dict[str, Any]:
    """Measure p50/p95/p99 latency (ms) across scales to verify NFR-02 (< 2000 ms)."""
    report: Dict[str, Any] = {}
    rng = np.random.default_rng(seed)

    for scale in scales:
        t0 = time.perf_counter()
        snap = DataLoader.from_csv("data") if scale == "small" else DataLoader.from_synthetic(scale=scale, seed=seed)
        load_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        store = UserFeatureStore(snap)
        search_pipe = SearchPipeline(snap, feature_store=store)
        rec_pipe = RecommenderPipeline(snap, feature_store=store, model=model)
        pop_pipe = PopularityPipeline(snap, feature_store=store)
        index_ms = (time.perf_counter() - t1) * 1000.0

        active_ids = store.active_user_ids
        skill_names = list(store.skill_name.values())
        sample_users = rng.choice(active_ids, size=min(n_queries, len(active_ids)), replace=False).tolist()
        sample_queries = [skill_names[i % len(skill_names)] for i in range(n_queries)]

        search_times, rec_times, pop_times = [], [], []
        for q in sample_queries:
            ts = time.perf_counter()
            search_pipe.search(SearchFilters(query=q, skill_type="OFFER"))
            search_times.append((time.perf_counter() - ts) * 1000.0)

        for uid in sample_users:
            tr = time.perf_counter()
            rec_pipe.recommend(int(uid))
            rec_times.append((time.perf_counter() - tr) * 1000.0)

        for _ in range(min(10, n_queries)):
            tp = time.perf_counter()
            pop_pipe.for_you_guest()
            pop_times.append((time.perf_counter() - tp) * 1000.0)

        def _pct(arr: List[float]) -> Dict[str, float]:
            a = np.asarray(arr, dtype=np.float64)
            return {
                "p50_ms": round(float(np.percentile(a, 50)), 2),
                "p95_ms": round(float(np.percentile(a, 95)), 2),
                "p99_ms": round(float(np.percentile(a, 99)), 2),
                "nfr02_pass_under_2000ms": bool(float(np.percentile(a, 99)) < 2000.0),
            }

        report[scale] = {
            "active_users": len(active_ids),
            "load_ms": round(load_ms, 2),
            "index_build_ms": round(index_ms, 2),
            "search": _pct(search_times),
            "recommend": _pct(rec_times),
            "popularity": _pct(pop_times),
        }

    return report
