"""Read-only data loading and leakage-free temporal snapshots.

Supports three backends without touching any existing application files:
  1. CSV snapshots (`data/*.csv`)
  2. In-memory synthetic generation via `scripts/generate_data.py` (read-only)
  3. Optional direct MySQL read-only connection via `DB_*` environment variables
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import pandas as pd

from .config import SystemSettings

REQUIRED_TABLES = (
    "User",
    "UserProfile",
    "Skill",
    "UserSkill",
    "Conversation",
    "ExchangeRequest",
    "Review",
    "Report",
    "SystemSetting",
)


def _to_naive_utc(series: pd.Series) -> pd.Series:
    dt = pd.to_datetime(series, errors="coerce", utc=True)
    return dt.dt.tz_convert("UTC").dt.tz_localize(None)


def _clean_str(series: pd.Series) -> pd.Series:
    return series.fillna("").astype(str)


def _clean_bool(series: pd.Series) -> pd.Series:
    if series.dtype == bool:
        return series
    return series.fillna(0).astype(int).astype(bool)


def _normalize_tables(raw: Dict[str, pd.DataFrame], reference_time: Optional[datetime] = None) -> "PlatformSnapshot":
    users = raw["User"].copy()
    users["user_id"] = users["user_id"].astype(int)
    users["username"] = _clean_str(users["username"])
    users["full_name"] = _clean_str(users["full_name"])
    users["role"] = _clean_str(users["role"])
    users["status"] = _clean_str(users["status"])
    for col in ("verified_at", "created_at", "last_active_at", "deleted_at"):
        if col in users.columns:
            users[col] = _to_naive_utc(users[col])

    profiles = raw["UserProfile"].copy()
    if len(profiles):
        profiles["user_id"] = profiles["user_id"].astype(int)
        profiles["bio"] = _clean_str(profiles["bio"])
        profiles["profile_image_url"] = _clean_str(profiles["profile_image_url"])
        if "updated_at" in profiles.columns:
            profiles["updated_at"] = _to_naive_utc(profiles["updated_at"])
    else:
        profiles = pd.DataFrame(columns=["user_id", "bio", "profile_image_url", "updated_at"])
    # Never carry private contact columns into the recommender/search snapshot.
    keep_profile_cols = [c for c in ("user_id", "bio", "profile_image_url", "updated_at") if c in profiles.columns]
    profiles = profiles[keep_profile_cols]

    skills = raw["Skill"].copy()
    skills["skill_id"] = skills["skill_id"].astype(int)
    skills["skill_name"] = _clean_str(skills["skill_name"])
    skills["category"] = _clean_str(skills["category"])
    skills["description"] = _clean_str(skills["description"])
    skills["is_active"] = _clean_bool(skills["is_active"])

    user_skills = raw["UserSkill"].copy()
    if len(user_skills):
        user_skills["user_skill_id"] = user_skills["user_skill_id"].astype(int)
        user_skills["user_id"] = user_skills["user_id"].astype(int)
        user_skills["skill_id"] = user_skills["skill_id"].astype(int)
        user_skills["skill_type"] = _clean_str(user_skills["skill_type"])
        user_skills["proficiency"] = _clean_str(user_skills["proficiency"])
        user_skills["description"] = _clean_str(user_skills["description"])
        user_skills["created_at"] = _to_naive_utc(user_skills["created_at"])
        user_skills["is_active"] = _clean_bool(user_skills["is_active"])

    conversations = raw["Conversation"].copy()
    if len(conversations):
        conversations["conversation_id"] = conversations["conversation_id"].astype(int)
        conversations["user_low_id"] = conversations["user_low_id"].astype(int)
        conversations["user_high_id"] = conversations["user_high_id"].astype(int)
        conversations["created_at"] = _to_naive_utc(conversations["created_at"])

    exchanges = raw["ExchangeRequest"].copy()
    if len(exchanges) and "requester_id" not in exchanges.columns:
        # ExchangeRequest is in BCNF: requester, recipient and conversation are not stored.
        # Derive them from the two listings, as the ExchangeRequestUsers view does.
        owner = dict(zip(user_skills["user_skill_id"], user_skills["user_id"]))
        pairs = {(int(low), int(high)): int(cid) for cid, low, high in zip(
            conversations["conversation_id"], conversations["user_low_id"], conversations["user_high_id"])}
        exchanges["requester_id"] = [owner[int(i)] for i in exchanges["requester_skill_id"]]
        exchanges["recipient_id"] = [owner[int(i)] for i in exchanges["recipient_skill_id"]]
        exchanges["conversation_id"] = [pairs[(min(a, b), max(a, b))] for a, b in zip(
            exchanges["requester_id"], exchanges["recipient_id"])]
    if len(exchanges):
        for col in ("request_id", "conversation_id", "requester_id", "recipient_id", "requester_skill_id", "recipient_skill_id"):
            exchanges[col] = exchanges[col].astype(int)
        exchanges["status"] = _clean_str(exchanges["status"])
        for col in ("created_at", "responded_at", "completed_at"):
            exchanges[col] = _to_naive_utc(exchanges[col])

    reviews = raw["Review"].copy()
    if len(reviews):
        for col in ("review_id", "exchange_request_id", "reviewer_id", "reviewed_user_id", "rating"):
            reviews[col] = reviews[col].astype(int)
        reviews["comment"] = _clean_str(reviews["comment"])
        reviews["created_at"] = _to_naive_utc(reviews["created_at"])

    reports = raw["Report"].copy()
    if len(reports):
        for col in ("report_id", "reporter_id", "reported_user_id"):
            reports[col] = reports[col].astype(int)
        reports["status"] = _clean_str(reports["status"])
        reports["created_at"] = _to_naive_utc(reports["created_at"])

    settings_df = raw["SystemSetting"].copy()
    settings_map: Dict[str, float] = {}
    if len(settings_df):
        for _, row in settings_df.iterrows():
            settings_map[str(row["setting_key"])] = float(row["setting_value"])
    settings = SystemSettings.from_mapping(settings_map)

    if reference_time is None:
        candidates = []
        for df, col in (
            (users, "last_active_at"),
            (conversations, "created_at"),
            (exchanges, "created_at"),
            (reviews, "created_at"),
        ):
            if len(df) and col in df.columns:
                mx = df[col].max()
                if pd.notna(mx):
                    candidates.append(mx.to_pydatetime())
        reference_time = max(candidates) if candidates else datetime.now(timezone.utc).replace(tzinfo=None)
    elif reference_time.tzinfo is not None:
        reference_time = reference_time.astimezone(timezone.utc).replace(tzinfo=None)

    return PlatformSnapshot(
        users=users,
        profiles=profiles,
        skills=skills,
        user_skills=user_skills,
        conversations=conversations,
        exchanges=exchanges,
        reviews=reviews,
        reports=reports,
        settings=settings,
        reference_time=reference_time,
    )


@dataclass
class PlatformSnapshot:
    """In-memory, immutable-by-convention snapshot of the platform tables."""

    users: pd.DataFrame
    profiles: pd.DataFrame
    skills: pd.DataFrame
    user_skills: pd.DataFrame
    conversations: pd.DataFrame
    exchanges: pd.DataFrame
    reviews: pd.DataFrame
    reports: pd.DataFrame
    settings: SystemSettings
    reference_time: datetime

    def with_settings(self, settings: SystemSettings) -> "PlatformSnapshot":
        return PlatformSnapshot(
            users=self.users,
            profiles=self.profiles,
            skills=self.skills,
            user_skills=self.user_skills,
            conversations=self.conversations,
            exchanges=self.exchanges,
            reviews=self.reviews,
            reports=self.reports,
            settings=settings,
            reference_time=self.reference_time,
        )

    def slice_before(self, cutoff: datetime) -> "PlatformSnapshot":
        """Return a strictly historical view where all events have timestamp < cutoff.

        Guarantees zero future leakage during temporal train/val/test evaluation:
        - `User.created_at < cutoff`; `last_active_at` is clamped/recomputed from pre-cutoff events.
        - `UserSkill.created_at < cutoff`.
        - `Conversation.created_at < cutoff`.
        - `ExchangeRequest.created_at < cutoff` with status rolled back if `completed_at >= cutoff`
          or `responded_at >= cutoff`.
        - `Review.created_at < cutoff` and `Report.created_at < cutoff`.
        """
        cut = pd.Timestamp(cutoff)
        if cut.tzinfo is not None:
            cut = cut.tz_convert("UTC").tz_localize(None)

        users = self.users[self.users["created_at"] < cut].copy()
        valid_user_ids = set(users["user_id"].tolist())
        profiles = self.profiles[self.profiles["user_id"].isin(valid_user_ids)].copy()

        user_skills = self.user_skills[
            (self.user_skills["created_at"] < cut) & (self.user_skills["user_id"].isin(valid_user_ids))
        ].copy()

        conversations = self.conversations[
            (self.conversations["created_at"] < cut)
            & (self.conversations["user_low_id"].isin(valid_user_ids))
            & (self.conversations["user_high_id"].isin(valid_user_ids))
        ].copy()

        exchanges = self.exchanges[
            (self.exchanges["created_at"] < cut)
            & (self.exchanges["requester_id"].isin(valid_user_ids))
            & (self.exchanges["recipient_id"].isin(valid_user_ids))
        ].copy()
        if len(exchanges):
            # Roll back transitions that occurred at or after the cutoff timestamp.
            future_completed = exchanges["completed_at"].notna() & (exchanges["completed_at"] >= cut)
            exchanges.loc[future_completed, "completed_at"] = pd.NaT
            exchanges.loc[future_completed & (exchanges["status"] == "COMPLETED"), "status"] = "ACCEPTED"

            future_responded = exchanges["responded_at"].notna() & (exchanges["responded_at"] >= cut)
            exchanges.loc[future_responded, "responded_at"] = pd.NaT
            exchanges.loc[
                future_responded & exchanges["status"].isin(["ACCEPTED", "REJECTED"]), "status"
            ] = "PENDING"

        reviews = self.reviews[
            (self.reviews["created_at"] < cut)
            & (self.reviews["reviewer_id"].isin(valid_user_ids))
            & (self.reviews["reviewed_user_id"].isin(valid_user_ids))
        ].copy()

        reports = self.reports[
            (self.reports["created_at"] < cut)
            & (self.reports["reporter_id"].isin(valid_user_ids))
            & (self.reports["reported_user_id"].isin(valid_user_ids))
        ].copy()

        # Recompute leak-free last_active_at strictly from events < cut
        if len(users):
            activity_frames = [
                users[["user_id", "created_at"]].rename(columns={"created_at": "ts"}),
            ]
            if len(user_skills):
                activity_frames.append(user_skills[["user_id", "created_at"]].rename(columns={"created_at": "ts"}))
            if len(exchanges):
                activity_frames.append(
                    exchanges[["requester_id", "created_at"]].rename(
                        columns={"requester_id": "user_id", "created_at": "ts"}
                    )
                )
                resp = exchanges[exchanges["responded_at"].notna()]
                if len(resp):
                    activity_frames.append(
                        resp[["recipient_id", "responded_at"]].rename(
                            columns={"recipient_id": "user_id", "responded_at": "ts"}
                        )
                    )
            if len(reviews):
                activity_frames.append(
                    reviews[["reviewer_id", "created_at"]].rename(
                        columns={"reviewer_id": "user_id", "created_at": "ts"}
                    )
                )
            all_act = pd.concat(activity_frames, ignore_index=True)
            last_act = all_act.groupby("user_id")["ts"].max()
            # Also keep original last_active_at if it was already < cut
            orig_valid = users["last_active_at"].where(users["last_active_at"] < cut)
            recomputed = users["user_id"].map(last_act)
            users["last_active_at"] = pd.concat([orig_valid, recomputed], axis=1).max(axis=1)

        return PlatformSnapshot(
            users=users,
            profiles=profiles,
            skills=self.skills.copy(),
            user_skills=user_skills,
            conversations=conversations,
            exchanges=exchanges,
            reviews=reviews,
            reports=reports,
            settings=self.settings,
            reference_time=cut.to_pydatetime(),
        )

    def active_user_ids(self) -> list[int]:
        return self.users.loc[self.users["status"] == "ACTIVE", "user_id"].astype(int).tolist()

    def summary(self) -> Dict[str, Any]:
        return {
            "users": int(len(self.users)),
            "active_users": int((self.users["status"] == "ACTIVE").sum()),
            "skills": int(len(self.skills)),
            "user_skills": int(len(self.user_skills)),
            "conversations": int(len(self.conversations)),
            "exchanges": int(len(self.exchanges)),
            "reviews": int(len(self.reviews)),
            "reports": int(len(self.reports)),
            "reference_time": self.reference_time.isoformat(),
        }


class DataLoader:
    """Factory methods to construct a `PlatformSnapshot` from CSV, synthetic, or MySQL sources."""

    @staticmethod
    def from_csv(data_dir: str | Path = "data", reference_time: Optional[datetime] = None) -> PlatformSnapshot:
        base = Path(data_dir)
        if not base.exists():
            raise FileNotFoundError(f"CSV data directory not found: {base}")
        raw: Dict[str, pd.DataFrame] = {}
        for table in REQUIRED_TABLES:
            path = base / f"{table}.csv"
            if not path.exists():
                raise FileNotFoundError(f"Missing required CSV file: {path}")
            raw[table] = pd.read_csv(path)
        return _normalize_tables(raw, reference_time=reference_time)

    @staticmethod
    def from_synthetic(
        scale: str = "medium",
        seed: int = 302,
        now: Optional[datetime] = None,
        repo_root: Optional[str | Path] = None,
    ) -> PlatformSnapshot:
        """Invoke `scripts/generate_data.py` read-only in memory without writing files."""
        root = Path(repo_root) if repo_root else Path(__file__).resolve().parent.parent
        scripts_dir = root / "scripts"
        if not (scripts_dir / "generate_data.py").exists():
            raise FileNotFoundError(f"scripts/generate_data.py not found under {scripts_dir}")

        added = False
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
            added = True
        try:
            import generate_data as gd  # type: ignore

            if scale not in gd.SCALES:
                raise ValueError(f"Unknown synthetic scale {scale!r}; choose from {sorted(gd.SCALES)}")
            run_now = now or datetime(2026, 12, 6, 0, 0, 0)
            tables_dict = gd.Generator(gd.SCALES[scale], seed, run_now).run().tables()
        finally:
            if added and str(scripts_dir) in sys.path:
                sys.path.remove(str(scripts_dir))

        raw: Dict[str, pd.DataFrame] = {}
        for table in REQUIRED_TABLES:
            cols, rows = tables_dict[table]
            raw[table] = pd.DataFrame(rows, columns=cols)
        return _normalize_tables(raw, reference_time=run_now)

    @staticmethod
    def from_mysql(
        host: Optional[str] = None,
        port: Optional[int] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
        reference_time: Optional[datetime] = None,
    ) -> PlatformSnapshot:
        """Optional read-only loader from MySQL using parameterized raw SQL."""
        import mysql.connector  # type: ignore

        conn = mysql.connector.connect(
            host=host or os.getenv("DB_HOST", "127.0.0.1"),
            port=int(port or os.getenv("DB_PORT", "3307")),
            user=user or os.getenv("DB_USER", "skills_app"),
            password=password if password is not None else os.environ["DB_PASSWORD"],
            database=database or os.getenv("DB_NAME", "skills_exchange"),
            autocommit=True,
            time_zone="+00:00",
        )
        queries = {
            "User": "SELECT user_id,email,username,full_name,role,status,verified_at,created_at,last_active_at,deleted_at FROM `User`",
            "UserProfile": "SELECT user_id,bio,profile_image_url,updated_at FROM UserProfile",
            "Skill": "SELECT skill_id,skill_name,category,description,is_active FROM Skill",
            "UserSkill": "SELECT user_skill_id,user_id,skill_id,skill_type,proficiency,description,created_at,is_active FROM UserSkill",
            "Conversation": "SELECT conversation_id,user_low_id,user_high_id,initiated_from_user_skill_id,created_at FROM Conversation",
            "ExchangeRequest": "SELECT request_id,conversation_id,requester_id,recipient_id,requester_skill_id,recipient_skill_id,status,note,created_at,responded_at,completed_at FROM ExchangeRequestUsers",
            "Review": "SELECT review_id,exchange_request_id,reviewer_id,reviewed_user_id,rating,comment,created_at FROM Review",
            "Report": "SELECT report_id,reporter_id,reported_user_id,conversation_id,reason,status,created_at FROM Report",
            "SystemSetting": "SELECT setting_key,setting_value,description,updated_by_id,updated_at FROM SystemSetting",
        }
        raw: Dict[str, pd.DataFrame] = {}
        try:
            cur = conn.cursor(dictionary=True)
            try:
                for table, sql in queries.items():
                    cur.execute(sql)
                    rows: Iterable[Dict[str, Any]] = cur.fetchall()
                    raw[table] = pd.DataFrame(rows)
            finally:
                cur.close()
        finally:
            conn.close()
        return _normalize_tables(raw, reference_time=reference_time)

    @staticmethod
    def from_db_module(reference_time: Optional[datetime] = None) -> PlatformSnapshot:
        """Read-only loader using the host app's `db.query` helper inside a Flask request."""
        import db as app_db  # type: ignore

        queries = {
            "User": "SELECT user_id,email,username,full_name,role,status,verified_at,created_at,last_active_at,deleted_at FROM `User`",
            "UserProfile": "SELECT user_id,bio,profile_image_url,updated_at FROM UserProfile",
            "Skill": "SELECT skill_id,skill_name,category,description,is_active FROM Skill",
            "UserSkill": "SELECT user_skill_id,user_id,skill_id,skill_type,proficiency,description,created_at,is_active FROM UserSkill",
            "Conversation": "SELECT conversation_id,user_low_id,user_high_id,initiated_from_user_skill_id,created_at FROM Conversation",
            "ExchangeRequest": "SELECT request_id,conversation_id,requester_id,recipient_id,requester_skill_id,recipient_skill_id,status,note,created_at,responded_at,completed_at FROM ExchangeRequestUsers",
            "Review": "SELECT review_id,exchange_request_id,reviewer_id,reviewed_user_id,rating,comment,created_at FROM Review",
            "Report": "SELECT report_id,reporter_id,reported_user_id,conversation_id,reason,status,created_at FROM Report",
            "SystemSetting": "SELECT setting_key,setting_value,description,updated_by_id,updated_at FROM SystemSetting",
        }
        raw: Dict[str, pd.DataFrame] = {}
        for table, sql in queries.items():
            rows = app_db.query(sql) or []
            raw[table] = pd.DataFrame(rows)
        return _normalize_tables(raw, reference_time=reference_time)
