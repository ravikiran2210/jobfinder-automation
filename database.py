"""
Persistent Deduplication & Run Audit Storage (`database.py`).
Uses SQLite (`data/job_search.db`) locally and automatically synchronizes a compact,
git-friendly JSON mirror (`data/seen_jobs_state.json`) so GitHub Actions workflows
can persist deduplication state reliably across ephemeral runners.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from config import DATA_DIR, DB_PATH, SEEN_JOBS_TTL_DAYS
from models import JobPosting, SourceStatus

STATE_JSON_PATH = DATA_DIR / "seen_jobs_state.json"

TRACKING_QUERY_KEYS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "refid",
    "trackingid",
    "trk",
    "gh_jid",
    "gh_src",
    "lever-source",
    "lever-origin",
    "src",
    "source",
    "fbclid",
    "gclid",
}


def canonicalize_url(url: str) -> str:
    """Normalize a job application URL by stripping tracking parameters and fragments."""
    if not url:
        return ""
    url = url.strip()
    try:
        parsed = urlparse(url)
        clean_query = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in TRACKING_QUERY_KEYS
        ]
        clean_path = parsed.path.rstrip("/") or "/"
        normalized = urlunparse(
            (
                parsed.scheme.lower() or "https",
                parsed.netloc.lower(),
                clean_path,
                "",
                urlencode(sorted(clean_query)),
                "",
            )
        )
        return normalized
    except Exception:
        return url


def normalize_token(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"\b(pvt\.?|ltd\.?|private|limited|inc\.?|corp\.?|corporation|llc|india|technologies|software|solutions)\b", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return re.sub(r"\s+", " ", text)


def compute_job_uid(job: JobPosting) -> str:
    """
    Generate a deterministic deduplication key based on normalized company, normalized
    job title, and normalized work mode / canonical city so identical jobs across
    LinkedIn + Naukri + Official Company Career Page merge cleanly.
    """
    comp = normalize_token(job.company) or "unknown"
    title = normalize_token(job.title)
    loc_key = "remote" if job.work_mode == "Remote" else normalize_token(job.location.split(",")[0])
    raw_key = f"{comp}::{title}::{loc_key}"
    digest = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:16]
    return f"{comp[:24].replace(' ', '_')}_{digest}"


class JobDatabase:
    def __init__(self, db_path: Path = DB_PATH, state_json_path: Path = STATE_JSON_PATH) -> None:
        self.db_path = db_path
        self.state_json_path = state_json_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()
        self._hydrate_from_json_mirror()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS seen_jobs (
                    uid TEXT PRIMARY KEY,
                    canonical_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT NOT NULL,
                    work_mode TEXT NOT NULL,
                    source TEXT NOT NULL,
                    match_percentage REAL NOT NULL,
                    posted_at TEXT,
                    first_seen_date TEXT NOT NULL,
                    last_seen_date TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_seen_jobs_url ON seen_jobs(canonical_url);
                CREATE INDEX IF NOT EXISTS idx_seen_jobs_first_seen ON seen_jobs(first_seen_date);

                CREATE TABLE IF NOT EXISTS search_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_timestamp TEXT NOT NULL,
                    raw_fetched INTEGER NOT NULL,
                    filtered_count INTEGER NOT NULL,
                    new_jobs_count INTEGER NOT NULL,
                    duplicates_skipped INTEGER NOT NULL,
                    sources_summary_json TEXT NOT NULL
                );
                """
            )

    def _hydrate_from_json_mirror(self) -> None:
        """
        Restore SQLite seen_jobs from `data/seen_jobs_state.json` if running on a fresh
        GitHub Actions VM where only git-tracked JSON state exists.
        """
        if not self.state_json_path.exists():
            return
        try:
            payload = json.loads(self.state_json_path.read_text(encoding="utf-8"))
            records = payload.get("seen_jobs", [])
            if not records:
                return
            with self._connect() as conn:
                for rec in records:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO seen_jobs (
                            uid, canonical_url, title, company, location, work_mode,
                            source, match_percentage, posted_at, first_seen_date, last_seen_date
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rec["uid"],
                            rec.get("canonical_url", ""),
                            rec.get("title", ""),
                            rec.get("company", ""),
                            rec.get("location", ""),
                            rec.get("work_mode", ""),
                            rec.get("source", ""),
                            float(rec.get("match_percentage", 0.0)),
                            rec.get("posted_at", ""),
                            rec.get("first_seen_date", ""),
                            rec.get("last_seen_date", ""),
                        ),
                    )
        except Exception as exc:
            print(f"[database] Warning: Could not hydrate from {self.state_json_path}: {exc}")

    def prune_expired(self, ttl_days: int = SEEN_JOBS_TTL_DAYS) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=ttl_days)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM seen_jobs WHERE last_seen_date < ?", (cutoff,))
            deleted = cur.rowcount
        self._export_json_mirror()
        return deleted

    def get_seen_sets(self) -> Tuple[Set[str], Set[str]]:
        """Return `(seen_uids, seen_canonical_urls)` currently tracked in storage."""
        with self._connect() as conn:
            rows = conn.execute("SELECT uid, canonical_url FROM seen_jobs").fetchall()
        uids = {r["uid"] for r in rows if r["uid"]}
        urls = {r["canonical_url"] for r in rows if r["canonical_url"]}
        return uids, urls

    def filter_and_record_new_jobs(
        self,
        jobs: List[JobPosting],
        persist: bool = True,
    ) -> Tuple[List[JobPosting], int]:
        """
        Deduplicate within the current batch (preferring official direct company links
        when the same job appears on both a portal and a company career page) AND filter
        against historical `seen_jobs` in SQLite.
        Returns `(new_jobs, duplicates_skipped)`.
        """
        # Step 1: Intra-batch merge preferring official company career links & higher info density
        merged_by_uid: Dict[str, JobPosting] = {}
        seen_batch_urls: Set[str] = set()

        # Sort so official direct company career links come first!
        ordered = sorted(
            jobs,
            key=lambda j: (
                0 if j.is_direct_company_link else 1,
                0 if j.source_category == "career_page" else 1,
                -len(j.description or ""),
            ),
        )

        intra_dups = 0
        for job in ordered:
            job.apply_url = canonicalize_url(job.apply_url) or job.apply_url
            job.uid = compute_job_uid(job)
            if job.apply_url in seen_batch_urls or job.uid in merged_by_uid:
                intra_dups += 1
                # Enrich existing entry if the duplicate had a longer JD or missing fields
                existing = merged_by_uid.get(job.uid)
                if existing and not existing.description and job.description:
                    existing.description = job.description
                continue
            seen_batch_urls.add(job.apply_url)
            merged_by_uid[job.uid] = job

        # Step 2: Check against persistent historical SQLite storage
        hist_uids, hist_urls = self.get_seen_sets()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        new_jobs: List[JobPosting] = []
        hist_dups = 0

        with self._connect() as conn:
            for job in merged_by_uid.values():
                if job.uid in hist_uids or job.apply_url in hist_urls:
                    hist_dups += 1
                    if persist:
                        conn.execute(
                            "UPDATE seen_jobs SET last_seen_date = ? WHERE uid = ? OR canonical_url = ?",
                            (today_str, job.uid, job.apply_url),
                        )
                    continue

                new_jobs.append(job)
                if persist:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO seen_jobs (
                            uid, canonical_url, title, company, location, work_mode,
                            source, match_percentage, posted_at, first_seen_date, last_seen_date
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            job.uid,
                            job.apply_url,
                            job.title,
                            job.company,
                            job.location,
                            job.work_mode,
                            job.source,
                            job.match_percentage,
                            job.posted_at.isoformat() if job.posted_at else "",
                            today_str,
                            today_str,
                        ),
                    )

        if persist:
            self._export_json_mirror()

        return new_jobs, (intra_dups + hist_dups)

    def record_run(
        self,
        raw_fetched: int,
        filtered_count: int,
        new_jobs_count: int,
        duplicates_skipped: int,
        statuses: List[SourceStatus],
    ) -> None:
        summary = [
            {
                "name": s.name,
                "category": s.category,
                "status": s.status,
                "jobs_fetched": s.jobs_fetched,
                "jobs_matched": s.jobs_matched,
                "message": s.message,
            }
            for s in statuses
        ]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO search_runs (
                    run_timestamp, raw_fetched, filtered_count,
                    new_jobs_count, duplicates_skipped, sources_summary_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    datetime.now(timezone.utc).isoformat(),
                    raw_fetched,
                    filtered_count,
                    new_jobs_count,
                    duplicates_skipped,
                    json.dumps(summary),
                ),
            )

    def _export_json_mirror(self) -> None:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT uid, canonical_url, title, company, location, work_mode,
                       source, match_percentage, posted_at, first_seen_date, last_seen_date
                FROM seen_jobs
                ORDER BY first_seen_date DESC, uid ASC
                """
            ).fetchall()
        payload = {
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "total_tracked": len(rows),
            "seen_jobs": [dict(r) for r in rows],
        }
        self.state_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
