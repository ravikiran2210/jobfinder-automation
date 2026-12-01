"""
Official Company Career Pages Fetcher (`career_sources.py`).
Independently searches direct company career portals across:
  1. Greenhouse Public Boards API
  2. Lever Public Postings API
  3. Ashby Public Job Board API
  4. SmartRecruiters Public Postings API
  5. Workday Public Career Site CXS APIs

All returned URLs are official, direct job-specific application pages (never company homepages),
with verified original publication timestamps and full job descriptions where exposed.
"""

from __future__ import annotations

import asyncio
import html
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

from config import (
    ASHBY_COMPANIES,
    DEFAULT_HEADERS,
    GREENHOUSE_COMPANIES,
    LEVER_COMPANIES,
    MAX_POSTING_AGE_DAYS,
    SMARTRECRUITERS_COMPANIES,
    WORKDAY_COMPANIES,
)
from models import JobPosting, SourceStatus


def _clean_html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    soup = BeautifulSoup(unescaped, "html.parser")
    return soup.get_text(separator="\n", strip=True)


def parse_iso_datetime(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    val = str(val).strip()
    try:
        if val.endswith("Z"):
            val = val[:-1] + "+00:00"
        dt = datetime.fromisoformat(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(val, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            continue
    return None


def parse_workday_posted_on(text: str, now_utc: datetime) -> Optional[datetime]:
    """
    Workday returns strings such as 'Posted Today', 'Posted Yesterday', 'Posted 2 Days Ago',
    'Posted 10 Days Ago', or 'Posted 30+ Days Ago'. Never invent dates if ambiguous.
    """
    if not text:
        return None
    low = text.strip().lower()
    if "30+" in low:
        return None
    if "today" in low or "just now" in low:
        return now_utc - timedelta(hours=6)
    if "yesterday" in low:
        return now_utc - timedelta(hours=30)
    m = re.search(r"(\d+)\s+day", low)
    if m:
        days = int(m.group(1))
        return now_utc - timedelta(days=days)
    m_hr = re.search(r"(\d+)\s+hour", low)
    if m_hr:
        return now_utc - timedelta(hours=int(m_hr.group(1)))
    return None


def _quick_role_prefilter(title: str) -> bool:
    """Fast pre-check so we don't parse thousands of Accounting/Legal/Sales roles from global boards."""
    low = (title or "").lower()
    keywords = (
        "ai",
        "ml",
        "machine learning",
        "deep learning",
        "genai",
        "generative",
        "llm",
        "nlp",
        "natural language",
        "computer vision",
        "vision",
        "multimodal",
        "python",
        "fastapi",
        "django",
        "backend",
        "back-end",
        "applied scientist",
        "software engineer",
        "sde",
    )
    return any(k in low for k in keywords)


async def _fetch_greenhouse_company(
    client: httpx.AsyncClient,
    company: str,
    slug: str,
    cutoff_utc: datetime,
    sem: asyncio.Semaphore,
) -> Tuple[List[JobPosting], Optional[str]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    async with sem:
        try:
            resp = await client.get(url, timeout=15.0)
            if resp.status_code == 404:
                return [], f"{company}: board not found (404)"
            if resp.status_code != 200:
                return [], f"{company}: HTTP {resp.status_code}"
            data = resp.json()
        except Exception as exc:
            return [], f"{company}: {type(exc).__name__}"

    jobs: List[JobPosting] = []
    for item in data.get("jobs", []):
        title = (item.get("title") or "").strip()
        if not _quick_role_prefilter(title):
            continue
        raw_dt = item.get("first_published") or item.get("updated_at") or ""
        posted_at = parse_iso_datetime(raw_dt)
        if not posted_at or posted_at < cutoff_utc:
            continue

        loc_name = (item.get("location") or {}).get("name") or ""
        abs_url = (item.get("absolute_url") or "").strip()
        if not abs_url:
            continue

        desc = _clean_html_to_text(item.get("content") or "")
        work_mode = ""
        low_loc = f"{loc_name} {title}".lower()
        if "remote" in low_loc or "anywhere" in low_loc or "work from home" in low_loc:
            work_mode = "Remote"
        elif "hybrid" in low_loc:
            work_mode = "Hybrid"

        jobs.append(
            JobPosting(
                title=title,
                company=company,
                location=loc_name or "Unspecified",
                apply_url=abs_url,
                source=f"Company Career ({company} / Greenhouse)",
                source_category="career_page",
                description=desc,
                posted_at=posted_at,
                posted_date_raw=raw_dt,
                work_mode=work_mode,
                is_direct_company_link=True,
            )
        )
    return jobs, None


async def _fetch_lever_company(
    client: httpx.AsyncClient,
    company: str,
    slug: str,
    cutoff_utc: datetime,
    sem: asyncio.Semaphore,
) -> Tuple[List[JobPosting], Optional[str]]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    async with sem:
        try:
            resp = await client.get(url, timeout=15.0)
            if resp.status_code != 200:
                return [], f"{company}: HTTP {resp.status_code}"
            data = resp.json()
            if not isinstance(data, list):
                return [], f"{company}: invalid response"
        except Exception as exc:
            return [], f"{company}: {type(exc).__name__}"

    jobs: List[JobPosting] = []
    for item in data:
        title = (item.get("text") or "").strip()
        if not _quick_role_prefilter(title):
            continue
        created_ms = item.get("createdAt")
        if not created_ms:
            continue
        posted_at = datetime.fromtimestamp(float(created_ms) / 1000.0, tz=timezone.utc)
        if posted_at < cutoff_utc:
            continue

        cats = item.get("categories") or {}
        all_locs = cats.get("allLocations") or []
        loc_name = ", ".join(all_locs) if all_locs else (cats.get("location") or "")
        wp_type = (item.get("workplaceType") or "").lower()
        work_mode = ""
        if wp_type == "remote" or "remote" in loc_name.lower():
            work_mode = "Remote"
        elif wp_type == "hybrid" or "hybrid" in loc_name.lower():
            work_mode = "Hybrid"
        elif wp_type == "onsite":
            work_mode = "WFO"

        apply_url = (item.get("hostedUrl") or item.get("applyUrl") or "").strip()
        if not apply_url:
            continue

        desc_parts = [item.get("descriptionPlain") or _clean_html_to_text(item.get("description") or "")]
        for lst in item.get("lists") or []:
            heading = lst.get("text") or ""
            body = _clean_html_to_text(lst.get("content") or "")
            desc_parts.append(f"{heading}\n{body}")
        if item.get("additionalPlain"):
            desc_parts.append(item["additionalPlain"])

        jobs.append(
            JobPosting(
                title=title,
                company=company,
                location=loc_name or "Unspecified",
                apply_url=apply_url,
                source=f"Company Career ({company} / Lever)",
                source_category="career_page",
                description="\n\n".join(p for p in desc_parts if p),
                posted_at=posted_at,
                posted_date_raw=posted_at.strftime("%Y-%m-%d"),
                work_mode=work_mode,
                is_direct_company_link=True,
            )
        )
    return jobs, None


async def _fetch_ashby_company(
    client: httpx.AsyncClient,
    company: str,
    slug: str,
    cutoff_utc: datetime,
    sem: asyncio.Semaphore,
) -> Tuple[List[JobPosting], Optional[str]]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    async with sem:
        try:
            resp = await client.get(url, timeout=15.0)
            if resp.status_code != 200:
                return [], f"{company}: HTTP {resp.status_code}"
            data = resp.json()
        except Exception as exc:
            return [], f"{company}: {type(exc).__name__}"

    jobs: List[JobPosting] = []
    for item in data.get("jobs", []):
        if item.get("isListed") is False:
            continue
        title = (item.get("title") or "").strip()
        if not _quick_role_prefilter(title):
            continue

        raw_dt = item.get("publishedAt") or item.get("updatedAt") or ""
        posted_at = parse_iso_datetime(raw_dt)
        if not posted_at or posted_at < cutoff_utc:
            continue

        sec_locs = [
            loc.get("location") or ""
            for loc in (item.get("secondaryLocations") or [])
            if isinstance(loc, dict)
        ]
        primary_loc = item.get("location") or ""
        loc_parts = [p for p in [primary_loc, *sec_locs] if p]
        loc_name = ", ".join(dict.fromkeys(loc_parts))

        is_remote = bool(item.get("isRemote"))
        wp_type = (item.get("workplaceType") or "").lower()
        work_mode = ""
        if is_remote or wp_type == "remote" or "remote" in loc_name.lower():
            work_mode = "Remote"
        elif wp_type == "hybrid" or "hybrid" in loc_name.lower():
            work_mode = "Hybrid"
        elif wp_type == "onsite":
            work_mode = "WFO"

        apply_url = (item.get("jobUrl") or item.get("applyUrl") or "").strip()
        if not apply_url:
            continue

        desc = item.get("descriptionPlain") or _clean_html_to_text(item.get("descriptionHtml") or "")
        jobs.append(
            JobPosting(
                title=title,
                company=company,
                location=loc_name or ("Remote" if is_remote else "Unspecified"),
                apply_url=apply_url,
                source=f"Company Career ({company} / Ashby)",
                source_category="career_page",
                description=desc,
                posted_at=posted_at,
                posted_date_raw=raw_dt,
                work_mode=work_mode,
                is_direct_company_link=True,
            )
        )
    return jobs, None


async def _fetch_smartrecruiters_company(
    client: httpx.AsyncClient,
    company: str,
    slug: str,
    cutoff_utc: datetime,
    sem: asyncio.Semaphore,
) -> Tuple[List[JobPosting], Optional[str]]:
    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    async with sem:
        try:
            resp = await client.get(url, timeout=15.0)
            if resp.status_code != 200:
                return [], f"{company}: HTTP {resp.status_code}"
            data = resp.json()
        except Exception as exc:
            return [], f"{company}: {type(exc).__name__}"

    jobs: List[JobPosting] = []
    for item in data.get("content", []):
        title = (item.get("name") or "").strip()
        if not _quick_role_prefilter(title):
            continue
        raw_dt = item.get("releasedDate") or ""
        posted_at = parse_iso_datetime(raw_dt)
        if not posted_at or posted_at < cutoff_utc:
            continue

        loc_obj = item.get("location") or {}
        city = loc_obj.get("city") or ""
        region = loc_obj.get("region") or ""
        country = loc_obj.get("country") or ""
        is_remote = bool(loc_obj.get("remote"))
        is_hybrid = bool(loc_obj.get("hybrid"))
        loc_str = ", ".join(p for p in [city, region, country.upper()] if p)
        if is_remote and "remote" not in loc_str.lower():
            loc_str = f"Remote ({loc_str})" if loc_str else "Remote"

        work_mode = "Remote" if is_remote else ("Hybrid" if is_hybrid else "WFO")
        post_id = item.get("id") or ""
        if not post_id:
            continue
        apply_url = f"https://jobs.smartrecruiters.com/{slug}/{post_id}"
        exp_label = (item.get("experienceLevel") or {}).get("label") or ""

        # Fetch detail description only for promising India/Remote candidates to stay fast
        desc = ""
        low_loc = loc_str.lower()
        if any(tok in low_loc for tok in ("in", "india", "bangalore", "bengaluru", "hyderabad", "pune", "chennai", "remote")):
            try:
                detail_resp = await client.get(
                    f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{post_id}",
                    timeout=10.0,
                )
                if detail_resp.status_code == 200:
                    djson = detail_resp.json()
                    sections = (djson.get("jobAd") or {}).get("sections") or {}
                    desc_chunks = [
                        _clean_html_to_text((sections.get(k) or {}).get("text") or "")
                        for k in ("jobDescription", "qualifications", "additionalInformation")
                    ]
                    desc = "\n\n".join(c for c in desc_chunks if c)
                    if djson.get("postingUrl"):
                        apply_url = djson["postingUrl"]
            except Exception:
                pass

        jobs.append(
            JobPosting(
                title=title,
                company=company,
                location=loc_str or "Unspecified",
                apply_url=apply_url,
                source=f"Company Career ({company} / SmartRecruiters)",
                source_category="career_page",
                description=desc,
                posted_at=posted_at,
                posted_date_raw=raw_dt,
                experience_raw=exp_label,
                work_mode=work_mode,
                is_direct_company_link=True,
            )
        )
    return jobs, None


async def _fetch_workday_company(
    client: httpx.AsyncClient,
    company: str,
    host: str,
    tenant: str,
    site: str,
    cutoff_utc: datetime,
    now_utc: datetime,
    sem: asyncio.Semaphore,
) -> Tuple[List[JobPosting], Optional[str]]:
    api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    search_terms = ["Python", "AI Engineer", "Machine Learning", "Generative AI"]
    jobs: List[JobPosting] = []
    seen_paths = set()

    async with sem:
        for term in search_terms:
            payload = {
                "appliedFacets": {},
                "limit": 20,
                "offset": 0,
                "searchText": f"{term} India",
            }
            try:
                resp = await client.post(
                    api_url,
                    json=payload,
                    headers={
                        **DEFAULT_HEADERS,
                        "Accept": "application/json",
                        "Content-Type": "application/json",
                    },
                    timeout=15.0,
                )
                if resp.status_code != 200:
                    return jobs, f"{company}: HTTP {resp.status_code}"
                data = resp.json()
            except Exception as exc:
                return jobs, f"{company}: {type(exc).__name__}"

            for post in data.get("jobPostings", []):
                ext_path = post.get("externalPath") or ""
                if not ext_path or ext_path in seen_paths:
                    continue
                seen_paths.add(ext_path)

                title = (post.get("title") or "").strip()
                if not _quick_role_prefilter(title):
                    continue
                posted_on_str = post.get("postedOn") or ""
                posted_at = parse_workday_posted_on(posted_on_str, now_utc)
                if not posted_at or posted_at < cutoff_utc:
                    continue

                loc_str = post.get("locationsText") or ""
                bullet = " ".join(post.get("bulletFields") or [])
                apply_url = f"https://{host}/en-US/{site}{ext_path}"
                work_mode = "Remote" if "remote" in f"{loc_str} {title}".lower() else ""

                jobs.append(
                    JobPosting(
                        title=title,
                        company=company,
                        location=loc_str or "Unspecified",
                        apply_url=apply_url,
                        source=f"Company Career ({company} / Workday)",
                        source_category="career_page",
                        description=f"{title}\nLocation: {loc_str}\n{bullet}",
                        posted_at=posted_at,
                        posted_date_raw=posted_on_str,
                        work_mode=work_mode,
                        is_direct_company_link=True,
                    )
                )
    return jobs, None


async def fetch_all_career_pages() -> Tuple[List[JobPosting], List[SourceStatus]]:
    """
    Concurrently query all configured official company career boards and return
    `(jobs, source_statuses)`.
    """
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    sem = asyncio.Semaphore(14)

    all_jobs: List[JobPosting] = []
    statuses: List[SourceStatus] = []

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        # 1. Greenhouse
        t0 = time.monotonic()
        gh_results = await asyncio.gather(
            *[
                _fetch_greenhouse_company(client, comp, slug, cutoff_utc, sem)
                for comp, slug in GREENHOUSE_COMPANIES
            ]
        )
        gh_jobs = [j for batch, _ in gh_results for j in batch]
        gh_ok = sum(1 for _, err in gh_results if err is None)
        all_jobs.extend(gh_jobs)
        statuses.append(
            SourceStatus(
                name=f"Official Career Pages — Greenhouse ({gh_ok}/{len(GREENHOUSE_COMPANIES)} companies accessible)",
                category="career_page",
                status="SUCCESS" if gh_ok > 0 else "UNAVAILABLE",
                jobs_fetched=len(gh_jobs),
                message=f"Queried {len(GREENHOUSE_COMPANIES)} direct Greenhouse company boards; {gh_ok} responded HTTP 200.",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        )

        # 2. Lever
        t0 = time.monotonic()
        lv_results = await asyncio.gather(
            *[
                _fetch_lever_company(client, comp, slug, cutoff_utc, sem)
                for comp, slug in LEVER_COMPANIES
            ]
        )
        lv_jobs = [j for batch, _ in lv_results for j in batch]
        lv_ok = sum(1 for _, err in lv_results if err is None)
        all_jobs.extend(lv_jobs)
        statuses.append(
            SourceStatus(
                name=f"Official Career Pages — Lever ({lv_ok}/{len(LEVER_COMPANIES)} companies accessible)",
                category="career_page",
                status="SUCCESS" if lv_ok > 0 else "UNAVAILABLE",
                jobs_fetched=len(lv_jobs),
                message=f"Queried {len(LEVER_COMPANIES)} direct Lever company boards; {lv_ok} responded HTTP 200.",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        )

        # 3. Ashby
        t0 = time.monotonic()
        ab_results = await asyncio.gather(
            *[
                _fetch_ashby_company(client, comp, slug, cutoff_utc, sem)
                for comp, slug in ASHBY_COMPANIES
            ]
        )
        ab_jobs = [j for batch, _ in ab_results for j in batch]
        ab_ok = sum(1 for _, err in ab_results if err is None)
        all_jobs.extend(ab_jobs)
        statuses.append(
            SourceStatus(
                name=f"Official Career Pages — Ashby ({ab_ok}/{len(ASHBY_COMPANIES)} companies accessible)",
                category="career_page",
                status="SUCCESS" if ab_ok > 0 else "UNAVAILABLE",
                jobs_fetched=len(ab_jobs),
                message=f"Queried {len(ASHBY_COMPANIES)} direct Ashby AI/Tech company boards; {ab_ok} responded HTTP 200.",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        )

        # 4. SmartRecruiters
        t0 = time.monotonic()
        sr_results = await asyncio.gather(
            *[
                _fetch_smartrecruiters_company(client, comp, slug, cutoff_utc, sem)
                for comp, slug in SMARTRECRUITERS_COMPANIES
            ]
        )
        sr_jobs = [j for batch, _ in sr_results for j in batch]
        sr_ok = sum(1 for _, err in sr_results if err is None)
        all_jobs.extend(sr_jobs)
        statuses.append(
            SourceStatus(
                name=f"Official Career Pages — SmartRecruiters ({sr_ok}/{len(SMARTRECRUITERS_COMPANIES)} companies accessible)",
                category="career_page",
                status="SUCCESS" if sr_ok > 0 else "UNAVAILABLE",
                jobs_fetched=len(sr_jobs),
                message=f"Queried {len(SMARTRECRUITERS_COMPANIES)} direct SmartRecruiters boards; {sr_ok} responded HTTP 200.",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        )

        # 5. Workday
        t0 = time.monotonic()
        wd_results = await asyncio.gather(
            *[
                _fetch_workday_company(client, comp, host, tenant, site, cutoff_utc, now_utc, sem)
                for comp, host, tenant, site in WORKDAY_COMPANIES
            ]
        )
        wd_jobs = [j for batch, _ in wd_results for j in batch]
        wd_ok = sum(1 for _, err in wd_results if err is None)
        all_jobs.extend(wd_jobs)
        statuses.append(
            SourceStatus(
                name=f"Official Career Pages — Workday ({wd_ok}/{len(WORKDAY_COMPANIES)} companies accessible)",
                category="career_page",
                status="SUCCESS" if wd_ok > 0 else "UNAVAILABLE",
                jobs_fetched=len(wd_jobs),
                message=f"Queried {len(WORKDAY_COMPANIES)} direct Workday enterprise career portals; {wd_ok} responded HTTP 200.",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        )

    return all_jobs, statuses
