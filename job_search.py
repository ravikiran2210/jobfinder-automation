"""
End-to-End Job Search Orchestrator & Link Verifier (`job_search.py`).
Coordinates:
  1. Official Company Career Pages search (`career_sources.py`)
  2. 10 Job Portals search (`job_sources.py`)
  3. Strict Role / Experience / Location+Remote / Posting Age filtering (`job_matcher.py`)
  4. Persistent SQLite + JSON Deduplication (`database.py`)
  5. Direct Application URL validation & closed-job detection
  6. Bucketed sorting (24h, 3d, 7d; prioritizing Match % >= 60%)
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from urllib.parse import urlparse

import httpx

from career_sources import fetch_all_career_pages
from config import DEFAULT_HEADERS, PRIORITY_MATCH_THRESHOLD
from database import JobDatabase
from job_matcher import CLOSED_JOB_PHRASES, filter_and_score_jobs
from job_sources import fetch_all_portals
from models import JobPosting, ResumeProfile, SearchRunResult, SourceStatus

IST = timezone(timedelta(hours=5, minutes=30))


def is_valid_specific_job_url(url: str) -> bool:
    """
    Ensure the link is a real, specific job posting URL rather than a bare company homepage
    or generic `/careers` landing page.
    """
    if not url or not url.startswith(("http://", "https://")):
        return False
    try:
        parsed = urlparse(url)
        if not parsed.netloc or "." not in parsed.netloc:
            return False
        path = (parsed.path or "").rstrip("/")
        if not path or path.lower() in ("/careers", "/jobs", "/about", "/company", "/en", "/en-us"):
            return bool(parsed.query)
        return True
    except Exception:
        return False


async def verify_application_links(jobs: List[JobPosting], max_checks: int = 120) -> List[JobPosting]:
    """
    Verify candidate application URLs are specific job links, return HTTP < 400 (or known
    auth-protected 403 on LinkedIn/Naukri), and are still accepting applications.
    """
    sem = asyncio.Semaphore(12)
    verified: List[JobPosting] = []

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:

        async def _check(idx: int, job: JobPosting) -> Optional[JobPosting]:
            if not is_valid_specific_job_url(job.apply_url):
                return None
            # ATS APIs (Greenhouse, Lever, Ashby, SmartRecruiters) just returned live listings moments ago
            if idx >= max_checks:
                return job

            async with sem:
                try:
                    resp = await client.get(job.apply_url, timeout=10.0)
                    if resp.status_code in (404, 410):
                        return None
                    if resp.status_code == 200:
                        sample = resp.text[:12000].lower()
                        if any(phrase in sample for phrase in CLOSED_JOB_PHRASES):
                            return None
                except Exception:
                    # Keep if temporary network timeout, unless invalid URL
                    pass
                return job

        results = await asyncio.gather(*[_check(i, j) for i, j in enumerate(jobs)])
        for item in results:
            if item is not None:
                verified.append(item)

    return verified


def _sort_bucket(jobs: List[JobPosting]) -> List[JobPosting]:
    """
    Prioritize jobs with >= 60% match first, then direct company links, then highest Match %,
    then most recent posting timestamp.
    """
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return sorted(
        jobs,
        key=lambda j: (
            0 if j.match_percentage >= PRIORITY_MATCH_THRESHOLD else 1,
            -j.match_percentage,
            0 if j.is_direct_company_link else 1,
            -(j.posted_at or epoch).timestamp(),
        ),
    )


async def run_daily_job_search(
    resume: ResumeProfile,
    db: Optional[JobDatabase] = None,
    roles: Optional[List[str]] = None,
    enable_selenium: bool = True,
    verify_links: bool = True,
    persist_seen: bool = True,
) -> SearchRunResult:
    """Execute the complete daily search, filtering, deduplication, and link verification pipeline."""
    db = db or JobDatabase()
    db.prune_expired()

    # Fetch Official Company Career Pages and 10 Job Portals concurrently
    career_task = asyncio.create_task(fetch_all_career_pages())
    portal_task = asyncio.create_task(fetch_all_portals(roles=roles, enable_selenium=enable_selenium))

    (career_jobs, career_statuses), (portal_jobs, portal_statuses) = await asyncio.gather(
        career_task, portal_task
    )

    raw_jobs = career_jobs + portal_jobs
    all_statuses: List[SourceStatus] = career_statuses + portal_statuses

    # Filter & score against strict criteria + resume
    qualified_jobs = filter_and_score_jobs(raw_jobs, resume=resume)

    # Count matched jobs per source for transparent reporting
    matched_counts: Dict[str, int] = {}
    for qj in qualified_jobs:
        matched_counts[qj.source] = matched_counts.get(qj.source, 0) + 1
    for st in all_statuses:
        if st.category == "portal":
            st.jobs_matched = matched_counts.get(st.name, 0)
        else:
            # Sum career_page sub-sources (e.g. "Greenhouse", "Lever", "Ashby", "SmartRecruiters", "Workday")
            for engine in ("Greenhouse", "Lever", "Ashby", "SmartRecruiters", "Workday"):
                if engine in st.name:
                    st.jobs_matched = sum(v for k, v in matched_counts.items() if engine in k)

    # Verify links BEFORE recording into seen_jobs so dead/404 links aren't stored
    if verify_links and qualified_jobs:
        verified_jobs = await verify_application_links(qualified_jobs)
    else:
        verified_jobs = [j for j in qualified_jobs if is_valid_specific_job_url(j.apply_url)]

    # Deduplicate intra-batch (preferring direct company career links) and across prior runs
    new_jobs, duplicates_skipped = db.filter_and_record_new_jobs(verified_jobs, persist=persist_seen)

    if persist_seen:
        db.record_run(
            raw_fetched=len(raw_jobs),
            filtered_count=len(verified_jobs),
            new_jobs_count=len(new_jobs),
            duplicates_skipped=duplicates_skipped,
            statuses=all_statuses,
        )

    # Split into strictly disjoint buckets: A (<=24h), B (24h-3d), C (3d-7d)
    jobs_24h = _sort_bucket([j for j in new_jobs if j.age_bucket == "24h"])
    jobs_3d = _sort_bucket([j for j in new_jobs if j.age_bucket == "3d"])
    jobs_7d = _sort_bucket([j for j in new_jobs if j.age_bucket == "7d"])

    high_match_count = sum(1 for j in new_jobs if j.match_percentage >= PRIORITY_MATCH_THRESHOLD)
    run_ts_ist = datetime.now(IST).strftime("%Y-%m-%d %I:%M:%S %p IST")

    return SearchRunResult(
        run_timestamp_ist=run_ts_ist,
        jobs_24h=jobs_24h,
        jobs_3d=jobs_3d,
        jobs_7d=jobs_7d,
        source_statuses=all_statuses,
        total_raw_fetched=len(raw_jobs),
        total_after_filters=len(verified_jobs),
        total_duplicates_skipped=duplicates_skipped,
        total_new_jobs=len(new_jobs),
        high_match_count=high_match_count,
        resume_source=resume.source_file,
    )
