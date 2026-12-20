"""Point-in-time feature extraction, TF-IDF profile embeddings, and TruncatedSVD CF."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd
from scipy import sparse
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize

from .config import PROFICIENCY_ORDER, SystemSettings, TrainingConfig
from .data import PlatformSnapshot


@dataclass
class UserProfileSummary:
    user_id: int
    username: str
    full_name: str
    bio: str
    offer_skills: Dict[int, int]  # skill_id -> proficiency int (1..3, default 2 if missing)
    learn_skills: Dict[int, int]  # skill_id -> proficiency int
    offer_categories: Set[str]
    learn_categories: Set[str]
    raw_avg_rating: float
    bayesian_rating: float
    review_count: int
    completed_exchanges: int
    completion_rate: float
    days_since_active: float
    activity_decay: float
    active_30d: float
    report_penalty: float


class UserFeatureStore:
    """Precomputed point-in-time user statistics, content vectors, and CF embeddings."""

    def __init__(
        self,
        snapshot: PlatformSnapshot,
        config: Optional[TrainingConfig] = None,
    ) -> None:
        self.snapshot = snapshot
        self.config = config or TrainingConfig()
        self.reference_time = snapshot.reference_time

        # Active skill catalog lookup
        active_skills_df = snapshot.skills[snapshot.skills["is_active"]]
        self.skill_name: Dict[int, str] = dict(
            zip(active_skills_df["skill_id"].astype(int), active_skills_df["skill_name"].astype(str))
        )
        self.skill_category: Dict[int, str] = dict(
            zip(active_skills_df["skill_id"].astype(int), active_skills_df["category"].astype(str))
        )
        self.active_skill_ids: Set[int] = set(self.skill_name.keys())

        # Active users indexing
        active_users = snapshot.users[snapshot.users["status"] == "ACTIVE"].sort_values("user_id")
        self.active_user_ids: List[int] = active_users["user_id"].astype(int).tolist()
        self.uid_to_idx: Dict[int, int] = {uid: i for i, uid in enumerate(self.active_user_ids)}

        # Build summaries, blocked partners, and inverted skill indices
        self.users: Dict[int, UserProfileSummary] = {}
        self.skill_to_offer_users: Dict[int, Set[int]] = {}
        self.skill_to_learn_users: Dict[int, Set[int]] = {}
        self.category_to_offer_users: Dict[str, Set[int]] = {}
        self.blocked_partners: Dict[int, Set[int]] = {}

        self._build_user_summaries(active_users)
        self._build_blocked_partners()

        # Vectorized content & CF representations
        self.learn_tfidf: Optional[sparse.csr_matrix] = None
        self.offer_tfidf: Optional[sparse.csr_matrix] = None
        self.cf_user_vecs: np.ndarray = np.zeros((len(self.active_user_ids), 1), dtype=np.float32)
        self.learn_cooc_vecs: np.ndarray = np.zeros((len(self.active_user_ids), 1), dtype=np.float32)
        self.offer_cooc_vecs: np.ndarray = np.zeros((len(self.active_user_ids), 1), dtype=np.float32)

        self._build_text_embeddings()
        self._build_cf_embeddings()

    def _build_user_summaries(self, active_users: pd.DataFrame) -> None:
        snap = self.snapshot
        bio_map = dict(zip(snap.profiles["user_id"].astype(int), snap.profiles["bio"].astype(str)))

        # Active listings joined with active skills
        us = snap.user_skills
        active_us = us[us["is_active"] & us["skill_id"].isin(self.active_skill_ids)].copy()

        offer_by_user: Dict[int, Dict[int, int]] = {}
        learn_by_user: Dict[int, Dict[int, int]] = {}
        self._offer_text_by_user: Dict[int, List[str]] = {}
        self._learn_text_by_user: Dict[int, List[str]] = {}

        for row in active_us.itertuples(index=False):
            uid = int(row.user_id)
            if uid not in self.uid_to_idx:
                continue
            sid = int(row.skill_id)
            prof = PROFICIENCY_ORDER.get(str(row.proficiency), 2)
            sname = self.skill_name[sid]
            scat = self.skill_category[sid]
            desc = str(row.description or "")
            phrase = f"{sname} {scat} {desc}".strip()

            if row.skill_type == "OFFER":
                offer_by_user.setdefault(uid, {})[sid] = prof
                self._offer_text_by_user.setdefault(uid, []).append(phrase)
                self.skill_to_offer_users.setdefault(sid, set()).add(uid)
                self.category_to_offer_users.setdefault(scat, set()).add(uid)
            elif row.skill_type == "LEARN":
                learn_by_user.setdefault(uid, {})[sid] = prof
                self._learn_text_by_user.setdefault(uid, []).append(phrase)
                self.skill_to_learn_users.setdefault(sid, set()).add(uid)

        # Reviews aggregation
        reviews = snap.reviews
        if len(reviews):
            global_mean = float(reviews["rating"].mean())
            rev_agg = reviews.groupby("reviewed_user_id")["rating"].agg(["mean", "count", "sum"])
            rev_mean = rev_agg["mean"].to_dict()
            rev_count = rev_agg["count"].to_dict()
            rev_sum = rev_agg["sum"].to_dict()
        else:
            global_mean = 3.5
            rev_mean, rev_count, rev_sum = {}, {}, {}

        # Exchange counts & completion rate
        completed_counts: Dict[int, int] = {}
        failed_counts: Dict[int, int] = {}
        if len(snap.exchanges):
            for status_val, target_dict in (
                ("COMPLETED", completed_counts),
                ("REJECTED", failed_counts),
                ("CANCELED", failed_counts),
            ):
                sub = snap.exchanges[snap.exchanges["status"] == status_val]
                if len(sub):
                    both = pd.concat([sub["requester_id"], sub["recipient_id"]], ignore_index=True)
                    for uid, cnt in both.value_counts().items():
                        target_dict[int(uid)] = target_dict.get(int(uid), 0) + int(cnt)

        # Report trust penalty (open / resolved reports against user; never exposes details)
        report_counts: Dict[int, int] = {}
        if len(snap.reports):
            bad_reports = snap.reports[snap.reports["status"].isin(["OPEN", "UNDER_REVIEW", "RESOLVED"])]
            if len(bad_reports):
                for uid, cnt in bad_reports["reported_user_id"].value_counts().items():
                    report_counts[int(uid)] = int(cnt)

        ref_ts = pd.Timestamp(self.reference_time)
        prior_m = self.config.bayesian_prior_m
        tau = self.config.activity_half_life_days

        for row in active_users.itertuples(index=False):
            uid = int(row.user_id)
            offers = offer_by_user.get(uid, {})
            learns = learn_by_user.get(uid, {})
            offer_cats = {self.skill_category[s] for s in offers}
            learn_cats = {self.skill_category[s] for s in learns}

            rcnt = int(rev_count.get(uid, 0))
            rsum = float(rev_sum.get(uid, 0.0))
            raw_avg = float(rev_mean.get(uid, 0.0)) if rcnt > 0 else 0.0
            bayes = (prior_m * global_mean + rsum) / (prior_m + rcnt)

            comp = int(completed_counts.get(uid, 0))
            fail = int(failed_counts.get(uid, 0))
            comp_rate = comp / max(1, comp + fail) if (comp + fail) > 0 else 0.5

            last_act = row.last_active_at
            if pd.notna(last_act):
                days = max(0.0, (ref_ts - pd.Timestamp(last_act)).total_seconds() / 86400.0)
            else:
                days = 365.0
            decay = math.exp(-days / tau)
            act_30d = 1.0 if days <= 30.0 else 0.0

            rep_cnt = report_counts.get(uid, 0)
            rep_pen = min(1.0, rep_cnt / 5.0)

            self.users[uid] = UserProfileSummary(
                user_id=uid,
                username=str(row.username),
                full_name=str(row.full_name),
                bio=bio_map.get(uid, ""),
                offer_skills=offers,
                learn_skills=learns,
                offer_categories=offer_cats,
                learn_categories=learn_cats,
                raw_avg_rating=raw_avg,
                bayesian_rating=bayes,
                review_count=rcnt,
                completed_exchanges=comp,
                completion_rate=comp_rate,
                days_since_active=days,
                activity_decay=decay,
                active_30d=act_30d,
                report_penalty=rep_pen,
            )

    def _build_blocked_partners(self) -> None:
        ex = self.snapshot.exchanges
        if not len(ex):
            return
        active_ex = ex[ex["status"].isin(["PENDING", "ACCEPTED"])]
        for row in active_ex.itertuples(index=False):
            u, v = int(row.requester_id), int(row.recipient_id)
            self.blocked_partners.setdefault(u, set()).add(v)
            self.blocked_partners.setdefault(v, set()).add(u)

    def _build_text_embeddings(self) -> None:
        n = len(self.active_user_ids)
        if n == 0:
            return
        learn_docs = [" ".join(self._learn_text_by_user.get(uid, [])) for uid in self.active_user_ids]
        offer_docs = [
            (" ".join(self._offer_text_by_user.get(uid, [])) + " " + self.users[uid].bio).strip()
            for uid in self.active_user_ids
        ]
        corpus = learn_docs + offer_docs
        if not any(corpus):
            return
        vec = TfidfVectorizer(max_features=2000, ngram_range=(1, 2), stop_words="english", sublinear_tf=True)
        try:
            mat = vec.fit_transform(corpus)
        except ValueError:
            return
        self.learn_tfidf = mat[:n]
        self.offer_tfidf = mat[n:]

    def _build_cf_embeddings(self) -> None:
        n = len(self.active_user_ids)
        if n < 3:
            return

        # 1. Implicit user-user interaction matrix (strictly from snapshot events)
        rows_idx: List[int] = []
        cols_idx: List[int] = []
        vals: List[float] = []

        snap = self.snapshot
        for row in snap.conversations.itertuples(index=False):
            u, v = int(row.user_low_id), int(row.user_high_id)
            if u in self.uid_to_idx and v in self.uid_to_idx:
                iu, iv = self.uid_to_idx[u], self.uid_to_idx[v]
                rows_idx.extend([iu, iv])
                cols_idx.extend([iv, iu])
                vals.extend([1.0, 1.0])

        status_weights = {"COMPLETED": 3.0, "ACCEPTED": 2.0, "PENDING": 1.0}
        for row in snap.exchanges.itertuples(index=False):
            w = status_weights.get(str(row.status), 0.0)
            if w <= 0:
                continue
            u, v = int(row.requester_id), int(row.recipient_id)
            if u in self.uid_to_idx and v in self.uid_to_idx:
                iu, iv = self.uid_to_idx[u], self.uid_to_idx[v]
                rows_idx.extend([iu, iv])
                cols_idx.extend([iv, iu])
                vals.extend([w, w])

        if rows_idx:
            mat = sparse.csr_matrix((vals, (rows_idx, cols_idx)), shape=(n, n), dtype=np.float32)
            k = min(self.config.cf_components, n - 1, max(2, len(set(rows_idx)) - 1))
            if k >= 2:
                svd = TruncatedSVD(n_components=k, random_state=self.config.seed)
                vecs = svd.fit_transform(mat)
                self.cf_user_vecs = normalize(vecs, norm="l2", axis=1).astype(np.float32)

        # 2. Bipartite user-skill co-occurrence embeddings (skill space)
        skill_ids = sorted(self.active_skill_ids)
        sid_to_col = {sid: j for j, sid in enumerate(skill_ids)}
        m = len(skill_ids)
        if m >= 3:
            r_idx, c_idx, v_val = [], [], []
            for uid, summary in self.users.items():
                iu = self.uid_to_idx[uid]
                for sid in set(summary.offer_skills) | set(summary.learn_skills):
                    r_idx.append(iu)
                    c_idx.append(sid_to_col[sid])
                    v_val.append(1.0)
            if r_idx:
                us_mat = sparse.csr_matrix((v_val, (r_idx, c_idx)), shape=(n, m), dtype=np.float32)
                ks = min(self.config.cf_components, m - 1, n - 1)
                if ks >= 2:
                    svd_s = TruncatedSVD(n_components=ks, random_state=self.config.seed)
                    # Item (skill) factors: shape (m, ks)
                    svd_s.fit(us_mat)
                    skill_factors = normalize(svd_s.components_.T, norm="l2", axis=1)

                    learn_vecs = np.zeros((n, ks), dtype=np.float32)
                    offer_vecs = np.zeros((n, ks), dtype=np.float32)
                    for uid, summary in self.users.items():
                        iu = self.uid_to_idx[uid]
                        if summary.learn_skills:
                            cols = [sid_to_col[s] for s in summary.learn_skills]
                            learn_vecs[iu] = skill_factors[cols].mean(axis=0)
                        if summary.offer_skills:
                            cols = [sid_to_col[s] for s in summary.offer_skills]
                            offer_vecs[iu] = skill_factors[cols].mean(axis=0)
                    self.learn_cooc_vecs = normalize(learn_vecs, norm="l2", axis=1).astype(np.float32)
                    self.offer_cooc_vecs = normalize(offer_vecs, norm="l2", axis=1).astype(np.float32)

    def extract_pair_features(self, viewer_id: int, candidate_ids: Sequence[int]) -> np.ndarray:
        """Return feature matrix of shape (len(candidate_ids), len(feature_names))."""
        num_cands = len(candidate_ids)
        num_feats = len(self.config.feature_names)
        if num_cands == 0:
            return np.zeros((0, num_feats), dtype=np.float32)

        viewer = self.users.get(viewer_id)
        if viewer is None:
            return np.zeros((num_cands, num_feats), dtype=np.float32)

        u_idx = self.uid_to_idx[viewer_id]
        cand_indices = np.array([self.uid_to_idx[cid] for cid in candidate_ids], dtype=np.int32)

        # Vectorized text cosine & CF dot products
        if self.learn_tfidf is not None and self.offer_tfidf is not None:
            cos_sim = (self.learn_tfidf[u_idx] @ self.offer_tfidf[cand_indices].T).toarray().ravel()
        else:
            cos_sim = np.zeros(num_cands, dtype=np.float32)

        cf_dots = self.cf_user_vecs[cand_indices] @ self.cf_user_vecs[u_idx]
        cooc_dots = self.offer_cooc_vecs[cand_indices] @ self.learn_cooc_vecs[u_idx]

        u_learn = viewer.learn_skills
        u_offer = viewer.offer_skills
        u_learn_cats = viewer.learn_categories
        n_u_learn = max(1, len(u_learn))
        n_u_offer = max(1, len(u_offer))

        X = np.zeros((num_cands, num_feats), dtype=np.float32)
        for i, cid in enumerate(candidate_ids):
            cand = self.users[cid]
            c_offer = cand.offer_skills
            c_learn = cand.learn_skills

            offered_overlap = [s for s in u_learn if s in c_offer]
            wanted_overlap = [s for s in u_offer if s in c_learn]
            n_off = len(offered_overlap)
            n_want = len(wanted_overlap)
            is_mutual = 1.0 if (n_off > 0 and n_want > 0) else 0.0

            cat_overlap = len(u_learn_cats & cand.offer_categories) / max(1, len(u_learn_cats)) if u_learn_cats else 0.0

            if n_off > 0:
                # Positive when candidate's offer proficiency meets or exceeds viewer's learn level
                fits = [max(0.0, (c_offer[s] - u_learn[s] + 2.0) / 4.0) for s in offered_overlap]
                prof_fit = float(sum(fits) / len(fits))
            else:
                prof_fit = 0.0

            X[i, 0] = float(n_off)
            X[i, 1] = float(n_want)
            X[i, 2] = is_mutual
            X[i, 3] = float(n_off + n_want)
            X[i, 4] = float(n_off) / n_u_learn
            X[i, 5] = float(n_want) / n_u_offer
            X[i, 6] = float(cat_overlap)
            X[i, 7] = prof_fit
            X[i, 8] = float(cos_sim[i])
            X[i, 9] = float(cf_dots[i])
            X[i, 10] = float(cooc_dots[i])
            X[i, 11] = cand.bayesian_rating / 5.0
            X[i, 12] = cand.raw_avg_rating / 5.0
            X[i, 13] = math.log1p(cand.review_count)
            X[i, 14] = math.log1p(cand.completed_exchanges)
            X[i, 15] = cand.completion_rate
            X[i, 16] = cand.activity_decay
            X[i, 17] = cand.active_30d
            X[i, 18] = cand.report_penalty

        return X

    @staticmethod
    def admin_weighted_score(X: np.ndarray, settings: SystemSettings) -> np.ndarray:
        """Compute normalized [0, 1] admin-weighted score honoring FR-16 SystemSetting weights."""
        if len(X) == 0:
            return np.zeros(0, dtype=np.float32)
        # Skill match signal: mutual match + normalized match count + category overlap
        skill_sig = np.clip(0.5 * X[:, 2] + 0.35 * np.minimum(X[:, 3] / 3.0, 1.0) + 0.15 * X[:, 6], 0.0, 1.0)
        rating_sig = np.clip(X[:, 11], 0.0, 1.0)  # bayesian_rating / 5
        exchange_sig = np.clip(np.expm1(X[:, 14]) / 10.0, 0.0, 1.0)  # min(completed / 10, 1)
        activity_sig = np.clip(X[:, 16], 0.0, 1.0)  # smooth activity_decay

        denom = max(
            1e-6,
            settings.skill_match_weight + settings.rating_weight + settings.exchange_weight + settings.activity_weight,
        )
        raw = (
            settings.skill_match_weight * skill_sig
            + settings.rating_weight * rating_sig
            + settings.exchange_weight * exchange_sig
            + settings.activity_weight * activity_sig
        )
        return (raw / denom).astype(np.float32)

    @staticmethod
    def sql_heuristic_score(X: np.ndarray) -> np.ndarray:
        """Exact lexicographic parity with queries.py RECOMMENDATIONS ORDER BY."""
        if len(X) == 0:
            return np.zeros(0, dtype=np.float32)
        # (is_mutual > 0) DESC, (offered + wanted) DESC, raw_avg_rating DESC
        return (X[:, 2] * 100.0 + X[:, 3] * 10.0 + X[:, 12]).astype(np.float32)

    def match_details(self, viewer_id: int, candidate_id: int) -> Tuple[List[str], List[str]]:
        """Return (skills candidate offers that viewer wants, skills candidate wants that viewer offers)."""
        viewer = self.users.get(viewer_id)
        cand = self.users.get(candidate_id)
        if viewer is None or cand is None:
            return [], []
        offered = [self.skill_name[s] for s in viewer.learn_skills if s in cand.offer_skills]
        wanted = [self.skill_name[s] for s in viewer.offer_skills if s in cand.learn_skills]
        return offered, wanted
