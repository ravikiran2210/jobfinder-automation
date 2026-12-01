"""
Shared data models for the Automated Daily Job Search System (`job_search`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional


@dataclass
class ResumeProfile:
    candidate_name: str
    experience_years: float
    confirmed_skills: List[str]
    raw_text: str = ""
    source_file: str = "confirmed_profile.json"


@dataclass
class JobPosting:
    title: str
    company: str
    location: str
    apply_url: str
    source: str  # e.g., "Greenhouse (Postman)", "LinkedIn", "Naukri"
    source_category: str = "portal"  # "career_page" or "portal"
    description: str = ""
    posted_at: Optional[datetime] = None  # Timezone-aware UTC datetime
    posted_date_raw: str = ""  # Original string from portal/API
    experience_raw: str = ""  # Original experience string if provided
    work_mode: str = ""  # "WFO", "Hybrid", or "Remote"
    is_direct_company_link: bool = False
    is_accepting_applications: bool = True
    canonical_role: str = ""
    min_exp_years: Optional[float] = None
    max_exp_years: Optional[float] = None
    match_percentage: float = 0.0
    matching_skills: List[str] = field(default_factory=list)
    missing_skills: List[str] = field(default_factory=list)
    age_bucket: str = ""  # "24h", "3d", "7d"
    uid: str = ""


@dataclass
class SourceStatus:
    name: str
    category: str  # "portal" or "career_page"
    status: str  # "SUCCESS", "EMPTY", "BLOCKED", "UNAVAILABLE", "ERROR"
    jobs_fetched: int = 0
    jobs_matched: int = 0
    message: str = ""
    duration_seconds: float = 0.0


@dataclass
class SearchRunResult:
    run_timestamp_ist: str
    jobs_24h: List[JobPosting]
    jobs_3d: List[JobPosting]
    jobs_7d: List[JobPosting]
    source_statuses: List[SourceStatus]
    total_raw_fetched: int = 0
    total_after_filters: int = 0
    total_duplicates_skipped: int = 0
    total_new_jobs: int = 0
    high_match_count: int = 0
    resume_source: str = ""
    report_paths: Dict[str, str] = field(default_factory=dict)
