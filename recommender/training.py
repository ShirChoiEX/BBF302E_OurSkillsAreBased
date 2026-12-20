"""Leakage-free temporal training regime, model selection, and artifact persistence."""
from __future__ import annotations

import inspect
import json
import warnings
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .config import TrainingConfig
from .data import PlatformSnapshot
from .evaluation import evaluate_ranker_on_ground_truth, evaluate_search_pipeline
from .features import UserFeatureStore
from .recommender import HeuristicRanker, RankerModel, SklearnProbRanker
from .search import SearchPipeline


def _collect_window_interactions(
    snapshot: PlatformSnapshot,
    start_ts: pd.Timestamp,
    end_ts: pd.Timestamp,
) -> Tuple[Dict[int, Dict[int, float]], Dict[int, Dict[int, float]]]:
    """Collect directed (viewer -> candidate) graded relevance and explicit negative pairs in [start_ts, end_ts).

    Graded relevance scale:
      3.0 : COMPLETED exchange with avg rating >= 4
      2.0 : COMPLETED exchange (unrated / rating < 4) or ACCEPTED exchange
      1.0 : Conversation initiated or PENDING exchange
      0.0 : REJECTED / CANCELED exchange (explicit negative)
    """
    positives: Dict[int, Dict[int, float]] = {}
    explicit_negs: Dict[int, Dict[int, float]] = {}

    def _record_pos(u: int, v: int, rel: float) -> None:
        if u == v:
            return
        d = positives.setdefault(u, {})
        if rel > d.get(v, 0.0):
            d[v] = rel

    # 1. Conversations in window (symmetric weak positive signal)
    convs = snapshot.conversations
    if len(convs):
        sub_c = convs[(convs["created_at"] >= start_ts) & (convs["created_at"] < end_ts)]
        for row in sub_c.itertuples(index=False):
            u, v = int(row.user_low_id), int(row.user_high_id)
            _record_pos(u, v, 1.0)
            _record_pos(v, u, 1.0)

    # 2. Reviews lookup by (exchange_request_id, reviewed_user_id)
    rev_lookup: Dict[Tuple[int, int], int] = {}
    if len(snapshot.reviews):
        for row in snapshot.reviews.itertuples(index=False):
            rev_lookup[(int(row.exchange_request_id), int(row.reviewed_user_id))] = int(row.rating)

    # 3. Exchange requests in window
    ex = snapshot.exchanges
    if len(ex):
        sub_e = ex[(ex["created_at"] >= start_ts) & (ex["created_at"] < end_ts)]
        for row in sub_e.itertuples(index=False):
            rid = int(row.request_id)
            u, v = int(row.requester_id), int(row.recipient_id)
            status = str(row.status)
            if status == "COMPLETED":
                r_v = rev_lookup.get((rid, v), 0)
                r_u = rev_lookup.get((rid, u), 0)
                _record_pos(u, v, 3.0 if r_v >= 4 else 2.0)
                _record_pos(v, u, 3.0 if r_u >= 4 else 2.0)
            elif status == "ACCEPTED":
                _record_pos(u, v, 2.0)
                _record_pos(v, u, 2.0)
            elif status == "PENDING":
                _record_pos(u, v, 1.0)
                _record_pos(v, u, 1.0)
            elif status in ("REJECTED", "CANCELED"):
                explicit_negs.setdefault(u, {})[v] = 0.0
                explicit_negs.setdefault(v, {})[u] = 0.0

    # Ensure explicit negatives do not overwrite positive interactions for the same pair
    for u, neg_map in explicit_negs.items():
        pos_map = positives.get(u, {})
        for v in list(neg_map.keys()):
            if v in pos_map:
                del neg_map[v]

    return positives, explicit_negs


def _build_training_dataset(
    history_store: UserFeatureStore,
    positives: Dict[int, Dict[int, float]],
    explicit_negs: Dict[int, Dict[int, float]],
    config: TrainingConfig,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Assemble (X, y_bin, sample_weight) with hard + uniform negative sampling."""
    rng = np.random.default_rng(config.seed)
    all_active = history_store.active_user_ids
    active_set = set(all_active)

    X_blocks: List[np.ndarray] = []
    y_list: List[int] = []
    w_list: List[float] = []

    rel_to_weight = {3.0: 2.0, 2.0: 1.5, 1.0: 1.0}

    for u, pos_map in positives.items():
        if u not in history_store.users:
            continue
        viewer = history_store.users[u]
        valid_pos = [(v, rel) for v, rel in pos_map.items() if v in active_set and v != u]
        if not valid_pos:
            continue

        pos_ids = {v for v, _ in valid_pos}
        neg_ids: List[int] = []

        # Include explicit negatives (REJECTED / CANCELED) first
        for v in explicit_negs.get(u, {}):
            if v in active_set and v != u and v not in pos_ids:
                neg_ids.append(v)

        target_negs = max(len(neg_ids), len(valid_pos) * config.negatives_per_positive)
        needed = target_negs - len(neg_ids)

        if needed > 0:
            used = pos_ids | set(neg_ids) | {u}
            # Hard negatives: share category or one-way skill with viewer but did not interact positively
            hard_pool: List[int] = []
            for cat in viewer.learn_categories:
                hard_pool.extend(history_store.category_to_offer_users.get(cat, set()))
            hard_pool = list(set(hard_pool) - used)

            n_hard = min(len(hard_pool), int(round(needed * config.hard_negative_ratio)))
            if n_hard > 0:
                chosen_hard = rng.choice(hard_pool, size=n_hard, replace=False).tolist()
                neg_ids.extend(chosen_hard)
                used.update(chosen_hard)

            n_rand = target_negs - len(neg_ids)
            if n_rand > 0:
                rand_pool = [cid for cid in all_active if cid not in used]
                if rand_pool:
                    chosen_rand = rng.choice(rand_pool, size=min(n_rand, len(rand_pool)), replace=False).tolist()
                    neg_ids.extend(chosen_rand)

        cands = [v for v, _ in valid_pos] + neg_ids
        X_u = history_store.extract_pair_features(u, cands)
        X_blocks.append(X_u)
        for _, rel in valid_pos:
            y_list.append(1)
            w_list.append(rel_to_weight.get(rel, 1.0))
        for _ in neg_ids:
            y_list.append(0)
            w_list.append(1.0)

    if not X_blocks:
        return (
            np.zeros((0, len(config.feature_names)), dtype=np.float32),
            np.zeros(0, dtype=np.int32),
            np.zeros(0, dtype=np.float32),
        )

    return (
        np.vstack(X_blocks).astype(np.float32),
        np.asarray(y_list, dtype=np.int32),
        np.asarray(w_list, dtype=np.float32),
    )


def _compute_temporal_cutoffs(
    snapshot: PlatformSnapshot,
    config: TrainingConfig,
) -> Tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp, pd.Timestamp]:
    """Compute (t_hist_end, t_train_end, t_val_end, t_max) from chronological interaction timestamps."""
    ts_parts = []
    if len(snapshot.conversations):
        ts_parts.append(snapshot.conversations["created_at"])
    if len(snapshot.exchanges):
        ts_parts.append(snapshot.exchanges["created_at"])
    if not ts_parts:
        raise ValueError("Snapshot contains no conversations or exchanges to form a temporal split.")

    all_ts = pd.concat(ts_parts, ignore_index=True).dropna().sort_values()
    if len(all_ts) < 10:
        raise ValueError(f"Need at least 10 interaction events for temporal splitting, got {len(all_ts)}.")

    # History warm-up for training features: first 35% of timeline; train labels from [35%, 70%)
    t_hist_end = pd.Timestamp(all_ts.quantile(config.train_quantile * 0.5))
    t_train_end = pd.Timestamp(all_ts.quantile(config.train_quantile))
    t_val_end = pd.Timestamp(all_ts.quantile(config.val_quantile))
    t_max = pd.Timestamp(all_ts.max()) + pd.Timedelta(seconds=1)
    return t_hist_end, t_train_end, t_val_end, t_max


def train_pipeline(
    snapshot: PlatformSnapshot,
    config: Optional[TrainingConfig] = None,
    artifact_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Run the full leakage-free temporal training, model comparison, and evaluation regime."""
    cfg = config or TrainingConfig()
    t_hist_end, t_train_end, t_val_end, t_max = _compute_temporal_cutoffs(snapshot, cfg)

    # Strictly leakage-free historical snapshots at each boundary
    snap_train_hist = snapshot.slice_before(t_hist_end.to_pydatetime())
    snap_val_hist = snapshot.slice_before(t_train_end.to_pydatetime())
    snap_test_hist = snapshot.slice_before(t_val_end.to_pydatetime())

    store_train = UserFeatureStore(snap_train_hist, config=cfg)
    store_val = UserFeatureStore(snap_val_hist, config=cfg)
    store_test = UserFeatureStore(snap_test_hist, config=cfg)

    train_pos, train_neg = _collect_window_interactions(snapshot, t_hist_end, t_train_end)
    val_pos, _ = _collect_window_interactions(snapshot, t_train_end, t_val_end)
    test_pos, _ = _collect_window_interactions(snapshot, t_val_end, t_max)

    X_train, y_train, w_train = _build_training_dataset(store_train, train_pos, train_neg, cfg)

    # Train candidate models
    trained_models: Dict[str, RankerModel] = {"heuristic": HeuristicRanker()}

    if len(X_train) >= 10 and len(np.unique(y_train)) >= 2:
        if "logreg" in cfg.model_candidates:
            reg_c = 0.1 if len(X_train) < 500 else 1.0
            lr_params = inspect.signature(LogisticRegression.__init__).parameters
            reg_kwarg = {"alpha": 1.0 / reg_c} if "alpha" in lr_params else {"C": reg_c}
            logreg = Pipeline(
                [
                    ("scaler", StandardScaler()),
                    (
                        "clf",
                        LogisticRegression(
                            max_iter=500,
                            class_weight="balanced",
                            random_state=cfg.seed,
                            **reg_kwarg,
                        ),
                    ),
                ]
            )
            logreg.fit(X_train, y_train, clf__sample_weight=w_train)
            trained_models["logreg"] = SklearnProbRanker("logreg", logreg, cfg.feature_names)

        if "hgbdt" in cfg.model_candidates:
            hgbdt = HistGradientBoostingClassifier(
                max_depth=4,
                learning_rate=0.05,
                max_iter=150,
                min_samples_leaf=20,
                l2_regularization=1.0,
                random_state=cfg.seed,
            )
            hgbdt.fit(X_train, y_train, sample_weight=w_train)
            trained_models["hgbdt"] = SklearnProbRanker("hgbdt", hgbdt, cfg.feature_names)

    # Evaluate all models on Validation and Test splits
    ndcg_key = f"ndcg@{cfg.eval_k}"
    val_metrics: Dict[str, Dict[str, float]] = {}
    test_metrics: Dict[str, Dict[str, float]] = {}

    for name, model in trained_models.items():
        # For the pure heuristic baseline, evaluate with beta=0 to reflect pure SQL ordering
        beta = 0.0 if name == "heuristic" else cfg.admin_blend_beta
        val_metrics[name] = evaluate_ranker_on_ground_truth(
            snap_val_hist, store_val, model, val_pos, cfg, admin_blend_beta=beta
        )
        test_metrics[name] = evaluate_ranker_on_ground_truth(
            snap_test_hist, store_test, model, test_pos, cfg, admin_blend_beta=beta
        )

    best_name = max(val_metrics, key=lambda m: (val_metrics[m][ndcg_key], val_metrics[m]["mrr"]))
    best_model = trained_models[best_name]

    # Search quality evaluation on full snapshot
    full_store = UserFeatureStore(snapshot, config=cfg)
    search_metrics = evaluate_search_pipeline(snapshot, SearchPipeline(snapshot, feature_store=full_store))

    # Extract feature importances / coefficients for interpretability
    feature_weights: Dict[str, float] = {}
    if isinstance(best_model, SklearnProbRanker) and best_name == "logreg":
        coefs = best_model.estimator.named_steps["clf"].coef_.ravel()
        feature_weights = {fn: round(float(c), 4) for fn, c in zip(cfg.feature_names, coefs)}

    report: Dict[str, Any] = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_summary": snapshot.summary(),
        "temporal_cutoffs": {
            "t_hist_end": t_hist_end.isoformat(),
            "t_train_end": t_train_end.isoformat(),
            "t_val_end": t_val_end.isoformat(),
            "t_max": t_max.isoformat(),
        },
        "training_samples": {
            "total_pairs": int(len(y_train)),
            "positives": int(np.sum(y_train == 1)),
            "negatives": int(np.sum(y_train == 0)),
        },
        "config": asdict(cfg),
        "selected_model": best_name,
        "validation_metrics": val_metrics,
        "test_metrics": test_metrics,
        "search_metrics": search_metrics,
        "feature_weights": feature_weights,
    }

    if artifact_dir is not None:
        out = Path(artifact_dir)
        out.mkdir(parents=True, exist_ok=True)
        joblib.dump(best_model, out / "model.joblib")
        (out / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        manifest = {
            "selected_model": best_name,
            "feature_names": list(cfg.feature_names),
            "admin_blend_beta": cfg.admin_blend_beta,
            "created_at_utc": report["created_at_utc"],
        }
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        report["artifact_dir"] = str(out)

    return {"model": best_model, "report": report}


def load_trained_model(artifact_dir: str | Path) -> RankerModel:
    """Reload a serialized ranker artifact from disk."""
    path = Path(artifact_dir) / "model.joblib"
    if not path.exists():
        raise FileNotFoundError(f"Trained model artifact not found: {path}")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return joblib.load(path)
