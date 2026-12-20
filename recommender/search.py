"""Hybrid Lexical (BM25) + Char N-gram (Typo-Tolerant) Search Pipeline (FR-12).

Strictly enforces:
  - Only ACTIVE users, active skills, and active listings are returned.
  - Hard filters: skill_type (OFFER/LEARN), category, min_proficiency, min_rating.
  - Admin-tunable SystemSetting weights: skill_match_weight, rating_weight,
    activity_weight, and search_limit pagination.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from .config import PROFICIENCY_ORDER, SearchFilters, SystemSettings
from .data import PlatformSnapshot
from .features import UserFeatureStore

TOKEN_RE = re.compile(r"[a-z0-9]+")
SUSPICIOUS_QUERY_RE = re.compile(r"['\"=;`]|--|\*/|/\*")
STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "with",
    }
)


def _tokenize(text: str) -> List[str]:
    return [tok for tok in TOKEN_RE.findall(text.lower()) if len(tok) >= 2 and tok not in STOP_WORDS]


class _FieldBM25Index:
    """Lightweight, fast BM25 index over weighted text fields."""

    def __init__(self, docs: List[List[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.n_docs = len(docs)
        self.doc_lens = np.array([len(d) for d in docs], dtype=np.float32)
        self.avgdl = float(self.doc_lens.mean()) if self.n_docs > 0 and self.doc_lens.sum() > 0 else 1.0

        df: Dict[str, int] = {}
        self.postings: Dict[str, List[Tuple[int, int]]] = {}
        for doc_id, tokens in enumerate(docs):
            tf: Dict[str, int] = {}
            for tok in tokens:
                tf[tok] = tf.get(tok, 0) + 1
            for tok, freq in tf.items():
                df[tok] = df.get(tok, 0) + 1
                self.postings.setdefault(tok, []).append((doc_id, freq))

        self.idf: Dict[str, float] = {
            tok: math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in df.items()
        }

    def score(self, query_tokens: List[str]) -> np.ndarray:
        scores = np.zeros(self.n_docs, dtype=np.float32)
        if not query_tokens or self.n_docs == 0:
            return scores
        for tok in query_tokens:
            postings = self.postings.get(tok)
            if not postings:
                continue
            idf = self.idf[tok]
            for doc_id, tf in postings:
                dl = self.doc_lens[doc_id]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / self.avgdl))
                scores[doc_id] += idf * (tf * (self.k1 + 1.0)) / max(1e-6, denom)
        return scores


@dataclass
class _IndexedListing:
    user_id: int
    skill_id: int
    skill_name: str
    category: str
    skill_type: str
    proficiency_rank: int
    proficiency_label: str
    description: str


class SearchPipeline:
    """FR-12 User Search with BM25 + Char N-gram fuzzy matching and SystemSetting ranking."""

    def __init__(self, snapshot: PlatformSnapshot, feature_store: Optional[UserFeatureStore] = None) -> None:
        self.snapshot = snapshot
        self.store = feature_store or UserFeatureStore(snapshot)

        # Build flat list of eligible (ACTIVE user, active skill, active listing) records
        self._listings: List[_IndexedListing] = []
        us = snapshot.user_skills
        active_us = us[us["is_active"] & us["skill_id"].isin(self.store.active_skill_ids)]
        for row in active_us.itertuples(index=False):
            uid = int(row.user_id)
            if uid not in self.store.users:
                continue
            sid = int(row.skill_id)
            prof_label = str(row.proficiency or "")
            self._listings.append(
                _IndexedListing(
                    user_id=uid,
                    skill_id=sid,
                    skill_name=self.store.skill_name[sid],
                    category=self.store.skill_category[sid],
                    skill_type=str(row.skill_type),
                    proficiency_rank=PROFICIENCY_ORDER.get(prof_label, 0),
                    proficiency_label=prof_label,
                    description=str(row.description or ""),
                )
            )

        # Build per-listing multi-field weighted BM25 documents and char n-gram TF-IDF matrix
        bm25_docs: List[List[str]] = []
        char_docs: List[str] = []
        for item in self._listings:
            u = self.store.users[item.user_id]
            # Field boosting via token repetition: skill_name (3x), category (2x), username/name (2x), desc/bio (1x)
            tokens = (
                _tokenize(item.skill_name) * 3
                + _tokenize(item.category) * 2
                + _tokenize(u.username) * 2
                + _tokenize(u.full_name)
                + _tokenize(item.description)
                + _tokenize(u.bio)
            )
            bm25_docs.append(tokens)
            char_docs.append(f"{item.skill_name} {item.category} {u.username}".lower())

        self._bm25 = _FieldBM25Index(bm25_docs)
        if char_docs:
            self._char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), max_features=8000, sublinear_tf=True)
            self._char_matrix = self._char_vec.fit_transform(char_docs)
        else:
            self._char_vec = None
            self._char_matrix = None

        # Precompute NumPy filter arrays for fast boolean masking
        self._l_uid = np.array([x.user_id for x in self._listings], dtype=np.int64)
        self._l_type = np.array([x.skill_type for x in self._listings], dtype=object)
        self._l_cat = np.array([x.category.lower() for x in self._listings], dtype=object)
        self._l_prof = np.array([x.proficiency_rank for x in self._listings], dtype=np.int32)
        self._l_rating = np.array(
            [self.store.users[x.user_id].raw_avg_rating for x in self._listings], dtype=np.float32
        )

    def search(
        self,
        filters: SearchFilters,
        settings: Optional[SystemSettings] = None,
    ) -> Dict[str, Any]:
        """Execute FR-12 search and return paginated user results with score breakdown."""
        cfg = settings or self.snapshot.settings
        n = len(self._listings)
        if n == 0:
            return {"results": [], "total_matches": 0, "page": filters.page, "limit": filters.limit or cfg.search_limit}

        # 1. Hard filter mask
        mask = self._l_type == filters.skill_type
        if filters.category:
            mask &= self._l_cat == filters.category.strip().lower()
        if filters.min_proficiency:
            min_rank = PROFICIENCY_ORDER[filters.min_proficiency]
            mask &= self._l_prof >= min_rank
        if filters.min_rating > 0.0:
            mask &= self._l_rating >= float(filters.min_rating)

        eligible_idx = np.flatnonzero(mask)
        if len(eligible_idx) == 0:
            return {"results": [], "total_matches": 0, "page": filters.page, "limit": filters.limit or cfg.search_limit}

        # 2. Text relevance (BM25 + char n-gram fuzzy + exact substring boost)
        q_raw = filters.query.strip().lower()
        q_tokens = _tokenize(q_raw)
        has_query = bool(q_raw)

        if has_query:
            bm25_all = self._bm25.score(q_tokens)
            bm25_sub = bm25_all[eligible_idx]
            if bm25_sub.max() > 0:
                bm25_norm = bm25_sub / bm25_sub.max()
            else:
                bm25_norm = np.zeros_like(bm25_sub)

            if self._char_vec is not None and self._char_matrix is not None:
                q_vec = self._char_vec.transform([q_raw])
                char_sim = (self._char_matrix[eligible_idx] @ q_vec.T).toarray().ravel().astype(np.float32)
            else:
                char_sim = np.zeros(len(eligible_idx), dtype=np.float32)

            # Exact substring match indicator on skill_name / category / username / bio (SQL LIKE parity)
            exact_sub = np.zeros(len(eligible_idx), dtype=np.float32)
            for pos, li in enumerate(eligible_idx):
                item = self._listings[li]
                u = self.store.users[item.user_id]
                if (
                    q_raw in item.skill_name.lower()
                    or q_raw in item.category.lower()
                    or q_raw in u.username.lower()
                    or q_raw in u.bio.lower()
                ):
                    exact_sub[pos] = 1.0

            text_score = 0.50 * bm25_norm + 0.30 * char_sim + 0.20 * exact_sub
            # Keep listings with exact/lexical match, or typo-tolerant char-ngram match on clean word queries
            allow_fuzzy = bool(q_tokens) and not SUSPICIOUS_QUERY_RE.search(q_raw)
            if allow_fuzzy:
                keep = (exact_sub > 0.0) | (bm25_sub > 0.0) | (char_sim >= 0.22)
            else:
                keep = (exact_sub > 0.0) | (bm25_sub > 0.0)
            eligible_idx = eligible_idx[keep]
            text_score = text_score[keep]
        else:
            text_score = np.ones(len(eligible_idx), dtype=np.float32)

        if len(eligible_idx) == 0:
            return {"results": [], "total_matches": 0, "page": filters.page, "limit": filters.limit or cfg.search_limit}

        # 3. Aggregate per user (matching skills + max/sum text relevance)
        user_best_text: Dict[int, float] = {}
        user_matched_skills: Dict[int, List[str]] = {}
        for pos, li in enumerate(eligible_idx):
            item = self._listings[li]
            uid = item.user_id
            sc = float(text_score[pos])
            if sc > user_best_text.get(uid, -1.0):
                user_best_text[uid] = sc
            skills_list = user_matched_skills.setdefault(uid, [])
            if item.skill_name not in skills_list:
                skills_list.append(item.skill_name)

        # 4. Compute final FR-12 score honoring SystemSetting weights
        scored_rows: List[Dict[str, Any]] = []
        for uid, best_text in user_best_text.items():
            u = self.store.users[uid]
            matched_skills = user_matched_skills[uid]
            # Blend text relevance with normalized matching-skill count (capped at 3)
            match_component = (0.75 * best_text + 0.25 * min(len(matched_skills) / 3.0, 1.0)) if has_query else min(
                len(matched_skills) / 3.0, 1.0
            )
            rating_component = u.raw_avg_rating / 5.0
            activity_component = u.active_30d

            final_score = (
                cfg.skill_match_weight * match_component
                + cfg.rating_weight * rating_component
                + cfg.activity_weight * activity_component
            )
            scored_rows.append(
                {
                    "user_id": uid,
                    "username": u.username,
                    "full_name": u.full_name,
                    "average_rating": round(u.raw_avg_rating, 4),
                    "review_count": u.review_count,
                    "matching_skills": len(matched_skills),
                    "matched_skill_names": matched_skills,
                    "score": round(float(final_score), 6),
                    "components": {
                        "text_relevance": round(float(best_text), 4),
                        "skill_match": round(float(match_component), 4),
                        "rating": round(float(rating_component), 4),
                        "activity": round(float(activity_component), 4),
                    },
                }
            )

        scored_rows.sort(key=lambda r: (-r["score"], r["user_id"]))
        page_limit = filters.limit or cfg.search_limit
        offset = (filters.page - 1) * page_limit
        paginated = scored_rows[offset : offset + page_limit]

        return {
            "results": paginated,
            "total_matches": len(scored_rows),
            "page": filters.page,
            "limit": page_limit,
        }

    def browse_skills(self, query: str = "", category: str = "") -> List[Dict[str, Any]]:
        """FR-12 skill catalog browse (parity with GET /api/skills)."""
        q = query.strip().lower()
        cat = category.strip().lower()
        rows: List[Dict[str, Any]] = []
        for sid, sname in self.store.skill_name.items():
            scat = self.store.skill_category[sid]
            if cat and scat.lower() != cat:
                continue
            if q and (q not in sname.lower() and q not in scat.lower()):
                continue
            rows.append(
                {
                    "skill_id": sid,
                    "skill_name": sname,
                    "category": scat,
                    "offer_count": len(self.store.skill_to_offer_users.get(sid, set())),
                    "learn_count": len(self.store.skill_to_learn_users.get(sid, set())),
                }
            )
        rows.sort(key=lambda r: (r["skill_name"].lower(), r["skill_id"]))
        return rows
