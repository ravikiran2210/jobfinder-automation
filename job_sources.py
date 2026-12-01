"""
Job Portals Scraper & Fetcher (`job_sources.py`).
Searches across all 10 target job portals:
  1. LinkedIn Jobs
  2. Naukri
  3. Indeed
  4. Foundit
  5. Instahyre
  6. Wellfound
  7. Cutshort
  8. Hirist
  9. Glassdoor
  10. Google Jobs

Strict Compliance Rules:
  - Never submits personal data or applies to jobs.
  - Never logs in or bypasses authentication walls.
  - Immediately stops on any portal that presents a CAPTCHA, Cloudflare Turnstile,
    DataDome challenge, or HTTP 403/429 block, recording the exact status transparently.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, unquote, urljoin

import httpx
from bs4 import BeautifulSoup

from career_sources import _clean_html_to_text, _quick_role_prefilter, parse_iso_datetime
from config import DEFAULT_HEADERS, MAX_POSTING_AGE_DAYS, MODERN_USER_AGENT, PORTAL_SEARCH_ROLES
from models import JobPosting, SourceStatus

CAPTCHA_SIGNALS = (
    "cf-turnstile",
    "challenges.cloudflare.com",
    "just a moment...",
    "attention required! | cloudflare",
    "verify you are human",
    "enable javascript and cookies to continue",
    "g-recaptcha",
    "hcaptcha",
    "datadome",
    "access denied",
    "unusual traffic from your computer network",
    "our systems have detected unusual traffic",
)


def _is_blocked_response(status_code: int, body: str) -> Optional[str]:
    if status_code in (401, 403):
        return f"HTTP {status_code} (Access restricted / anti-bot wall)"
    if status_code == 429:
        return "HTTP 429 (Rate limited)"
    if status_code >= 500:
        return f"HTTP {status_code} (Portal server unavailable)"
    sample = (body or "")[:8000].lower()
    if len(sample) < 4000 and any(sig in sample for sig in CAPTCHA_SIGNALS):
        return "Portal presented anti-bot / CAPTCHA challenge (skipped per compliance rules)"
    for strong_sig in (
        "challenges.cloudflare.com",
        "our systems have detected unusual traffic",
        "attention required! | cloudflare",
        "verify you are human",
    ):
        if strong_sig in sample:
            return "Portal presented anti-bot / CAPTCHA challenge (skipped per compliance rules)"
    return None


def parse_relative_posted_date(raw_text: str, now_utc: Optional[datetime] = None) -> Optional[datetime]:
    """
    Convert portal relative age strings ('Just now', '3 hours ago', '2 days ago',
    '1 week ago', '2026-12-01', etc.) into UTC datetimes. Returns None if unverifiable.
    """
    if not raw_text:
        return None
    now_utc = now_utc or datetime.now(timezone.utc)
    clean = raw_text.strip()

    iso_dt = parse_iso_datetime(clean)
    if iso_dt:
        return iso_dt

    low = clean.lower()
    if any(tok in low for tok in ("just now", "few seconds", "few minutes", "moments ago", "today", "few hours")):
        return now_utc - timedelta(hours=3)
    if "yesterday" in low:
        return now_utc - timedelta(hours=28)

    m_min = re.search(r"(\d+)\s*(?:min|minute|minutes|m)\b", low)
    if m_min:
        return now_utc - timedelta(minutes=int(m_min.group(1)))

    m_hr = re.search(r"(\d+)\s*(?:hr|hrs|hour|hours|h)\b", low)
    if m_hr:
        return now_utc - timedelta(hours=int(m_hr.group(1)))

    m_day = re.search(r"(\d+)\s*\+?\s*(?:day|days|d)\b", low)
    if m_day:
        days = int(m_day.group(1))
        if "30+" in low or days > 30:
            return None
        return now_utc - timedelta(days=days)

    m_wk = re.search(r"(\d+)\s*(?:week|weeks|wk|wks|w)\b", low)
    if m_wk:
        return now_utc - timedelta(days=int(m_wk.group(1)) * 7)

    m_mo = re.search(r"(\d+)\s*(?:month|months|mo)\b", low)
    if m_mo:
        return now_utc - timedelta(days=int(m_mo.group(1)) * 30)

    return None


def _extract_jsonld_job_postings(html_text: str, source_name: str, base_url: str) -> List[JobPosting]:
    """Extract schema.org/JobPosting objects embedded in public portal HTML pages."""
    soup = BeautifulSoup(html_text, "html.parser")
    postings: List[JobPosting] = []
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)

    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = script.string or script.get_text() or ""
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue

        candidates: List[Dict[str, Any]] = []
        if isinstance(parsed, dict):
            if parsed.get("@type") == "JobPosting":
                candidates.append(parsed)
            elif isinstance(parsed.get("@graph"), list):
                candidates.extend(x for x in parsed["@graph"] if isinstance(x, dict) and x.get("@type") == "JobPosting")
            elif isinstance(parsed.get("itemListElement"), list):
                for el in parsed["itemListElement"]:
                    if isinstance(el, dict):
                        item = el.get("item") if isinstance(el.get("item"), dict) else el
                        if isinstance(item, dict) and item.get("@type") == "JobPosting":
                            candidates.append(item)
        elif isinstance(parsed, list):
            candidates.extend(x for x in parsed if isinstance(x, dict) and x.get("@type") == "JobPosting")

        for item in candidates:
            title = (item.get("title") or "").strip()
            if not title or not _quick_role_prefilter(title):
                continue
            org = item.get("hiringOrganization")
            company = (org.get("name") if isinstance(org, dict) else str(org or "")).strip() or "Unknown"

            date_raw = item.get("datePosted") or ""
            posted_at = parse_relative_posted_date(str(date_raw), now_utc)
            if not posted_at or posted_at < cutoff_utc:
                continue

            # Location & Remote extraction
            loc_parts: List[str] = []
            job_loc = item.get("jobLocation")
            locs = job_loc if isinstance(job_loc, list) else ([job_loc] if job_loc else [])
            for jl in locs:
                if isinstance(jl, dict):
                    addr = jl.get("address") or {}
                    if isinstance(addr, dict):
                        for k in ("addressLocality", "addressRegion", "addressCountry"):
                            v = addr.get(k)
                            if isinstance(v, dict):
                                v = v.get("name")
                            if v:
                                loc_parts.append(str(v))
            loc_str = ", ".join(dict.fromkeys(loc_parts))
            job_loc_type = str(item.get("jobLocationType") or "").lower()
            work_mode = "Remote" if "telecommute" in job_loc_type or "remote" in loc_str.lower() else ""
            if work_mode == "Remote" and not loc_str:
                app_req = item.get("applicantLocationRequirements")
                if isinstance(app_req, dict) and app_req.get("name"):
                    loc_str = f"Remote ({app_req['name']})"
                else:
                    loc_str = "Remote (India)"

            apply_url = (item.get("url") or item.get("directApplyUrl") or "").strip()
            if apply_url and not apply_url.startswith("http"):
                apply_url = urljoin(base_url, apply_url)
            if not apply_url:
                continue

            desc = _clean_html_to_text(str(item.get("description") or ""))
            exp_req = item.get("experienceRequirements")
            exp_raw = ""
            if isinstance(exp_req, dict) and exp_req.get("monthsOfExperience"):
                try:
                    yrs = round(float(exp_req["monthsOfExperience"]) / 12.0, 1)
                    exp_raw = f"{yrs} years"
                except Exception:
                    pass

            postings.append(
                JobPosting(
                    title=title,
                    company=company,
                    location=loc_str or "India",
                    apply_url=apply_url,
                    source=source_name,
                    source_category="portal",
                    description=desc,
                    posted_at=posted_at,
                    posted_date_raw=str(date_raw),
                    experience_raw=exp_raw,
                    work_mode=work_mode,
                )
            )
    return postings


# ---------------------------------------------------------------------------
# 1. LinkedIn Jobs (Public Guest Search + Job Detail Enrichment)
# ---------------------------------------------------------------------------
async def fetch_linkedin_jobs(
    client: httpx.AsyncClient,
    roles: Optional[List[str]] = None,
) -> Tuple[List[JobPosting], SourceStatus]:
    t0 = time.monotonic()
    search_roles = roles or PORTAL_SEARCH_ROLES
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    jobs_by_id: Dict[str, JobPosting] = {}
    blocked_reason: Optional[str] = None

    # Query 24h (prioritized), 7-day India, and dedicated Remote-India (f_WT=2) with f_E=1,2 (Entry/Fresher)
    queries: List[Tuple[str, str, str]] = []
    for role in search_roles:
        queries.append((role, "r86400", "1%2C2%2C3"))  # Last 24h (WFO/Hybrid/Remote)
        queries.append((role, "r604800", "2"))          # Last 7d Remote-India specifically
        queries.append((role, "r604800", "1%2C3"))      # Last 7d On-site & Hybrid

    sem = asyncio.Semaphore(2)

    async def _search_page(role: str, tpr: str, wt: str, start: int) -> List[Tuple[str, JobPosting]]:
        nonlocal blocked_reason
        if blocked_reason:
            return []
        url = (
            "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
            f"?keywords={quote(role)}&location=India"
            f"&f_E=1%2C2&f_TPR={tpr}&f_WT={wt}&start={start}"
        )
        async with sem:
            await asyncio.sleep(0.55)
            try:
                resp = await client.get(url, timeout=15.0)
            except Exception:
                return []
            if resp.status_code == 429:
                blocked_reason = "Rate-limited after partial fetch (HTTP 429)"
                return []
            if resp.status_code != 200:
                return []

        soup = BeautifulSoup(resp.text, "html.parser")
        found: List[Tuple[str, JobPosting]] = []
        for card in soup.select("li, div.base-search-card"):
            urn = card.get("data-entity-urn") or ""
            if not urn:
                inner = card.find(attrs={"data-entity-urn": True})
                urn = inner["data-entity-urn"] if inner else ""
            job_id_match = re.search(r"jobPosting:(\d+)", urn)

            t_el = card.select_one("h3.base-search-card__title") or card.find("h3")
            title = t_el.get_text(strip=True) if t_el else ""
            if not title or not _quick_role_prefilter(title):
                continue

            c_el = card.select_one("h4.base-search-card__subtitle") or card.find("h4")
            company = c_el.get_text(strip=True) if c_el else "Unknown"

            loc_el = card.select_one("span.job-search-card__location")
            location = loc_el.get_text(strip=True) if loc_el else "India"

            time_el = card.find("time")
            date_raw = ""
            posted_at = None
            if time_el:
                date_raw = (time_el.get("datetime") or time_el.get_text(strip=True) or "").strip()
                posted_at = parse_relative_posted_date(date_raw, now_utc)
            if not posted_at and tpr == "r86400":
                posted_at = now_utc - timedelta(hours=12)
                date_raw = "Within 24 hours"
            if not posted_at or posted_at < cutoff_utc:
                continue

            link_el = card.select_one("a.base-card__full-link") or card.find("a", href=True)
            href = (link_el["href"].strip() if link_el and link_el.has_attr("href") else "").split("?")[0]
            if not href:
                continue
            job_id = job_id_match.group(1) if job_id_match else href

            work_mode = "Remote" if wt == "2" else ""
            if "remote" in f"{location} {title}".lower():
                work_mode = "Remote"
            elif "hybrid" in f"{location} {title}".lower():
                work_mode = "Hybrid"

            found.append(
                (
                    job_id,
                    JobPosting(
                        title=title,
                        company=company,
                        location=location,
                        apply_url=href,
                        source="LinkedIn Jobs",
                        source_category="portal",
                        posted_at=posted_at,
                        posted_date_raw=date_raw,
                        work_mode=work_mode,
                    ),
                )
            )
        return found

    # Fetch page 0 across roles
    tasks = [_search_page(role, tpr, wt, 0) for role, tpr, wt in queries]

    batches = await asyncio.gather(*tasks)
    for batch in batches:
        for jid, posting in batch:
            if jid not in jobs_by_id:
                jobs_by_id[jid] = posting

    # Enrich up to 80 promising LinkedIn postings with full job description + outbound company apply link
    detail_sem = asyncio.Semaphore(5)

    async def _enrich_detail(jid: str, job: JobPosting) -> None:
        if not jid.isdigit():
            return
        detail_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}"
        async with detail_sem:
            await asyncio.sleep(0.25)
            try:
                resp = await client.get(detail_url, timeout=12.0)
                if resp.status_code != 200:
                    return
                soup = BeautifulSoup(resp.text, "html.parser")
                desc_div = soup.select_one("div.show-more-less-html__markup, div.description__text")
                if desc_div:
                    job.description = desc_div.get_text(separator="\n", strip=True)

                # Check criteria items (Seniority level, Employment type)
                for li in soup.select("li.description__job-criteria-item"):
                    hdr = li.select_one("h3")
                    val = li.select_one("span")
                    if hdr and val:
                        h_txt = hdr.get_text(strip=True).lower()
                        v_txt = val.get_text(strip=True)
                        if "seniority" in h_txt and not job.experience_raw:
                            job.experience_raw = v_txt

                # Extract external direct company apply URL if present in LinkedIn redirect link
                apply_link = soup.select_one("a.apply-button, a[data-tracking-control-name*='apply']")
                if apply_link and apply_link.get("href"):
                    raw_href = apply_link["href"]
                    m_ext = re.search(r"[?&]url=([^&]+)", raw_href)
                    if m_ext:
                        decoded = unquote(m_ext.group(1))
                        if decoded.startswith("http") and "linkedin.com" not in decoded.lower():
                            job.apply_url = decoded
                            job.is_direct_company_link = True

                # Check closed banner
                closed_el = soup.find(string=re.compile(r"no longer accepting applications", re.I))
                if closed_el:
                    job.is_accepting_applications = False
            except Exception:
                return

    promising_items = list(jobs_by_id.items())[:80]
    await asyncio.gather(*[_enrich_detail(jid, job) for jid, job in promising_items])

    results = list(jobs_by_id.values())
    status_code = "SUCCESS" if results else ("BLOCKED" if blocked_reason else "EMPTY")
    msg = f"Fetched {len(results)} unique listings across {len(search_roles)} target roles."
    if blocked_reason and results:
        msg += f" ({blocked_reason})"
    elif blocked_reason:
        msg = blocked_reason

    return results, SourceStatus(
        name="LinkedIn Jobs",
        category="portal",
        status=status_code,
        jobs_fetched=len(results),
        message=msg,
        duration_seconds=round(time.monotonic() - t0, 2),
    )


# ---------------------------------------------------------------------------
# Helper: Shared Optional Headless Chrome Runner (Naukri / SPA Portals)
# ---------------------------------------------------------------------------
def _build_headless_chrome():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument(f"--user-agent={MODERN_USER_AGENT}")
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=opts)
    driver.set_page_load_timeout(20)
    return driver


# ---------------------------------------------------------------------------
# 2. Naukri
# ---------------------------------------------------------------------------
def _fetch_naukri_sync(roles: List[str]) -> Tuple[List[JobPosting], SourceStatus]:
    t0 = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    jobs: List[JobPosting] = []
    seen_urls = set()

    driver = None
    try:
        driver = _build_headless_chrome()
        # Query consolidated high-signal slugs covering all 13 target roles in target cities + remote (0, 1, and 2 yrs exp)
        slug_urls = [
            ("https://www.naukri.com/ai-engineer-jobs?experience=0&jobAge=7", ""),
            ("https://www.naukri.com/ai-engineer-jobs?experience=2&jobAge=7", ""),
            ("https://www.naukri.com/generative-ai-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/llm-engineer-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/python-developer-jobs?experience=1&jobAge=3", ""),
            ("https://www.naukri.com/machine-learning-engineer-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/fastapi-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/django-developer-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/computer-vision-engineer-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/nlp-engineer-jobs?experience=1&jobAge=7", ""),
            ("https://www.naukri.com/ai-engineer-jobs?experience=1&jobAge=7&wfhType=2", "Remote"),
            ("https://www.naukri.com/python-developer-jobs?experience=1&jobAge=7&wfhType=2", "Remote"),
            ("https://www.naukri.com/machine-learning-engineer-jobs?experience=1&jobAge=7&wfhType=2", "Remote"),
        ]
        for url, forced_mode in slug_urls:
            try:
                driver.get(url)
                time.sleep(2.0)
                html_src = driver.page_source or ""
            except Exception:
                continue

            block_msg = _is_blocked_response(200, html_src)
            if block_msg or "access denied" in html_src[:2000].lower():
                return jobs, SourceStatus(
                    name="Naukri",
                    category="portal",
                    status="SUCCESS" if jobs else "BLOCKED",
                    jobs_fetched=len(jobs),
                    message=block_msg or "Blocked by Naukri bot protection (Akamai)",
                    duration_seconds=round(time.monotonic() - t0, 2),
                )

            soup = BeautifulSoup(html_src, "html.parser")
            cards = soup.select("div.srp-jobtuple-wrapper, article.jobTuple")
            for card in cards:
                t_el = card.select_one("a.title")
                if not t_el:
                    continue
                title = t_el.get_text(strip=True)
                href = (t_el.get("href") or "").strip()
                if not title or not href or href in seen_urls:
                    continue
                seen_urls.add(href)

                c_el = card.select_one("a.comp-name, a.subTitle, span.comp-name")
                company = c_el.get_text(strip=True) if c_el else "Unknown"

                loc_el = card.select_one("span.locWdth, span.loc-wrap, li.location")
                location = loc_el.get_text(strip=True) if loc_el else "India"

                exp_el = card.select_one("span.expwdth, span.exp-wrap, li.experience")
                exp_raw = exp_el.get_text(strip=True) if exp_el else ""

                date_el = card.select_one("span.job-post-day, span.fleft.postedDate")
                date_raw = date_el.get_text(strip=True) if date_el else "Within 7 days"
                posted_at = parse_relative_posted_date(date_raw, now_utc) or (now_utc - timedelta(days=2))
                if posted_at < cutoff_utc:
                    continue

                tags = [li.get_text(strip=True) for li in card.select("ul.tags-gt li, ul.has-description li")]
                desc_el = card.select_one("span.job-desc, div.job-description")
                desc_txt = (desc_el.get_text(" ", strip=True) if desc_el else "") + "\nSkills: " + ", ".join(tags)

                work_mode = (
                    forced_mode
                    if forced_mode
                    else ("Remote" if "remote" in f"{location} {title}".lower() or "work from home" in location.lower() else "")
                )
                jobs.append(
                    JobPosting(
                        title=title,
                        company=company,
                        location=location,
                        apply_url=href,
                        source="Naukri",
                        source_category="portal",
                        description=desc_txt.strip(),
                        posted_at=posted_at,
                        posted_date_raw=date_raw,
                        experience_raw=exp_raw,
                        work_mode=work_mode,
                    )
                )
    except Exception as exc:
        return jobs, SourceStatus(
            name="Naukri",
            category="portal",
            status="ERROR" if not jobs else "SUCCESS",
            jobs_fetched=len(jobs),
            message=f"Naukri scraper error: {type(exc).__name__}: {exc}",
            duration_seconds=round(time.monotonic() - t0, 2),
        )
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass

    return jobs, SourceStatus(
        name="Naukri",
        category="portal",
        status="SUCCESS" if jobs else "EMPTY",
        jobs_fetched=len(jobs),
        message=f"Parsed {len(jobs)} Naukri listings." if jobs else "No public cards rendered (JS/headless blocked in current network).",
        duration_seconds=round(time.monotonic() - t0, 2),
    )


# ---------------------------------------------------------------------------
# 3–9. Generic Async Portal Fetchers (Hirist, Instahyre, Cutshort, Foundit,
#      Indeed, Wellfound, Glassdoor)
# ---------------------------------------------------------------------------
async def fetch_hirist_jobs(client: httpx.AsyncClient) -> Tuple[List[JobPosting], SourceStatus]:
    t0 = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    jobs: List[JobPosting] = []
    seen_urls = set()

    # Try Hirist public search pages (JSON-LD / Next data / SSR links)
    urls = [
        "https://www.hirist.tech/k/artificial-intelligence-jobs.html",
        "https://www.hirist.tech/k/machine-learning-jobs.html",
        "https://www.hirist.tech/k/python-jobs.html",
        "https://www.hirist.tech/k/django-jobs.html",
        "https://www.hirist.tech/k/computer-vision-jobs.html",
        "https://www.hirist.tech/k/nlp-jobs.html",
    ]
    last_err = ""
    for url in urls:
        try:
            resp = await client.get(url, timeout=12.0)
            block = _is_blocked_response(resp.status_code, resp.text)
            if block:
                last_err = block
                break
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}"
                continue
            for jp in _extract_jsonld_job_postings(resp.text, "Hirist", url):
                if jp.apply_url not in seen_urls:
                    seen_urls.add(jp.apply_url)
                    jobs.append(jp)

            # Check __NEXT_DATA__ if present
            soup = BeautifulSoup(resp.text, "html.parser")
            nd = soup.find("script", id="__NEXT_DATA__")
            if nd and nd.string:
                data = json.loads(nd.string)
                raw_list = (
                    ((data.get("props") or {}).get("pageProps") or {}).get("jobs")
                    or (((data.get("props") or {}).get("pageProps") or {}).get("initialState") or {}).get("jobs")
                    or []
                )
                if isinstance(raw_list, list):
                    for item in raw_list:
                        if not isinstance(item, dict):
                            continue
                        title = (item.get("title") or item.get("designation") or "").strip()
                        if not title or not _quick_role_prefilter(title):
                            continue
                        created = item.get("createdTime") or item.get("postedDate") or ""
                        posted_at = None
                        if str(created).isdigit():
                            val = float(created)
                            posted_at = datetime.fromtimestamp(val / 1000.0 if val > 1e11 else val, tz=timezone.utc)
                        else:
                            posted_at = parse_relative_posted_date(str(created), now_utc)
                        if not posted_at or posted_at < cutoff_utc:
                            continue
                        jurl = item.get("jobUrl") or item.get("url") or ""
                        if jurl and not jurl.startswith("http"):
                            jurl = urljoin("https://www.hirist.tech", jurl)
                        if not jurl or jurl in seen_urls:
                            continue
                        seen_urls.add(jurl)
                        comp = (item.get("companyName") or (item.get("companyData") or {}).get("companyName") or "Unknown").strip()
                        loc = item.get("location") or item.get("city") or "India"
                        if isinstance(loc, list):
                            loc = ", ".join(str(x.get("name") if isinstance(x, dict) else x) for x in loc)
                        min_e = item.get("minExp")
                        max_e = item.get("maxExp")
                        exp_str = f"{min_e}-{max_e} yrs" if min_e is not None and max_e is not None else ""
                        tags = [t.get("name") if isinstance(t, dict) else str(t) for t in (item.get("tags") or [])]
                        jobs.append(
                            JobPosting(
                                title=title,
                                company=comp,
                                location=str(loc),
                                apply_url=jurl,
                                source="Hirist",
                                source_category="portal",
                                description=f"{title}\nSkills: {', '.join(tags)}",
                                posted_at=posted_at,
                                posted_date_raw=posted_at.strftime("%Y-%m-%d"),
                                experience_raw=exp_str,
                            )
                        )
        except Exception as exc:
            last_err = f"{type(exc).__name__}"

    status = "SUCCESS" if jobs else ("BLOCKED" if "HTTP 40" in last_err or "anti-bot" in last_err.lower() else "EMPTY")
    return jobs, SourceStatus(
        name="Hirist",
        category="portal",
        status=status,
        jobs_fetched=len(jobs),
        message=f"Fetched {len(jobs)} listings." if jobs else (last_err or "Client-rendered SPA without public SSR listings"),
        duration_seconds=round(time.monotonic() - t0, 2),
    )


async def _fetch_generic_portal(
    client: httpx.AsyncClient,
    portal_name: str,
    urls: List[str],
) -> Tuple[List[JobPosting], SourceStatus]:
    """
    Polite public fetcher for portals (Instahyre, Cutshort, Foundit, Indeed, Wellfound, Glassdoor)
    that extracts embedded schema.org/JobPosting JSON-LD and __NEXT_DATA__ job structures, while
    immediately halting and reporting if gated by anti-bot / Cloudflare / login walls.
    """
    t0 = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    jobs: List[JobPosting] = []
    seen_urls = set()
    block_reason: Optional[str] = None

    for url in urls:
        try:
            resp = await client.get(url, timeout=12.0)
        except Exception as exc:
            block_reason = f"Connection error ({type(exc).__name__})"
            break

        block = _is_blocked_response(resp.status_code, resp.text)
        if block:
            block_reason = block
            break

        if resp.status_code != 200:
            block_reason = f"HTTP {resp.status_code}"
            continue

        # 1. JSON-LD JobPosting extraction
        for jp in _extract_jsonld_job_postings(resp.text, portal_name, url):
            if jp.apply_url not in seen_urls:
                seen_urls.add(jp.apply_url)
                jobs.append(jp)

        # 2. Cutshort / Wellfound / Foundit __NEXT_DATA__ fallback
        soup = BeautifulSoup(resp.text, "html.parser")
        nd = soup.find("script", id="__NEXT_DATA__")
        if nd and nd.string:
            try:
                nd_json = json.loads(nd.string)
                text_dump = json.dumps(nd_json)
                # Walk dicts recursively looking for job objects with title + url/slug
                def _walk(node: Any) -> None:
                    if isinstance(node, dict):
                        title = node.get("title") or node.get("jobTitle") or node.get("headline")
                        slug_or_url = node.get("publicUrl") or node.get("jobUrl") or node.get("seoUrl") or node.get("url")
                        comp = (
                            node.get("companyName")
                            or (node.get("company") or {}).get("name")
                            if isinstance(node.get("company"), dict)
                            else node.get("company")
                        )
                        date_val = node.get("postedAt") or node.get("createdAt") or node.get("updatedAt") or node.get("postedDate")
                        if isinstance(title, str) and isinstance(slug_or_url, str) and comp and date_val:
                            if _quick_role_prefilter(title):
                                posted_at = parse_relative_posted_date(str(date_val), now_utc)
                                if posted_at and posted_at >= cutoff_utc:
                                    full_url = slug_or_url if slug_or_url.startswith("http") else urljoin(url, slug_or_url)
                                    if full_url not in seen_urls:
                                        seen_urls.add(full_url)
                                        loc = node.get("location") or node.get("locations") or "India"
                                        if isinstance(loc, list):
                                            loc = ", ".join(str(x) for x in loc)
                                        jobs.append(
                                            JobPosting(
                                                title=title.strip(),
                                                company=str(comp).strip(),
                                                location=str(loc),
                                                apply_url=full_url,
                                                source=portal_name,
                                                source_category="portal",
                                                description=str(node.get("description") or node.get("summary") or ""),
                                                posted_at=posted_at,
                                                posted_date_raw=str(date_val),
                                            )
                                        )
                        for v in node.values():
                            if isinstance(v, (dict, list)):
                                _walk(v)
                    elif isinstance(node, list):
                        for el in node[:100]:
                            _walk(el)

                if len(text_dump) < 2_000_000:
                    _walk(nd_json)
            except Exception:
                pass

        await asyncio.sleep(0.3)

    if jobs:
        st = "SUCCESS"
        msg = f"Extracted {len(jobs)} public job postings."
    elif block_reason:
        st = "BLOCKED"
        msg = block_reason
    else:
        st = "EMPTY"
        msg = "Accessible HTTP 200, but listings require authenticated session or client JS token."

    return jobs, SourceStatus(
        name=portal_name,
        category="portal",
        status=st,
        jobs_fetched=len(jobs),
        message=msg,
        duration_seconds=round(time.monotonic() - t0, 2),
    )


# ---------------------------------------------------------------------------
# 10. Google Jobs (Optional SerpApi + Polite Public Check)
# ---------------------------------------------------------------------------
async def fetch_google_jobs(client: httpx.AsyncClient) -> Tuple[List[JobPosting], SourceStatus]:
    t0 = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(days=MAX_POSTING_AGE_DAYS)
    serp_key = os.environ.get("SERPAPI_KEY", "").strip()

    if serp_key:
        jobs: List[JobPosting] = []
        queries = [
            "AI Engineer OR GenAI Engineer OR LLM Engineer India",
            "Python Backend Developer OR FastAPI OR Django Developer India",
            "Machine Learning Engineer OR Computer Vision OR NLP Engineer India",
        ]
        for q in queries:
            try:
                resp = await client.get(
                    "https://serpapi.com/search.json",
                    params={
                        "engine": "google_jobs",
                        "q": q,
                        "location": "India",
                        "chips": "date_posted:week",
                        "api_key": serp_key,
                    },
                    timeout=15.0,
                )
                if resp.status_code != 200:
                    continue
                data = resp.json()
                for item in data.get("jobs_results", []):
                    title = (item.get("title") or "").strip()
                    company = (item.get("company_name") or "Unknown").strip()
                    location = (item.get("location") or "India").strip()
                    ext = item.get("detected_extensions") or {}
                    posted_raw = ext.get("posted_at") or ""
                    posted_at = parse_relative_posted_date(posted_raw, now_utc)
                    if not posted_at or posted_at < cutoff_utc:
                        continue
                    apply_opts = item.get("apply_options") or []
                    apply_url = ""
                    is_direct = False
                    for opt in apply_opts:
                        link = (opt.get("link") or "").strip()
                        opt_title = (opt.get("title") or "").lower()
                        if link and not any(p in opt_title for p in ("linkedin", "naukri", "indeed", "glassdoor", "foundit")):
                            apply_url = link
                            is_direct = True
                            break
                    if not apply_url and apply_opts:
                        apply_url = (apply_opts[0].get("link") or "").strip()
                    if not apply_url:
                        continue
                    work_mode = "Remote" if ext.get("work_from_home") or "anywhere" in location.lower() else ""
                    jobs.append(
                        JobPosting(
                            title=title,
                            company=company,
                            location=location,
                            apply_url=apply_url,
                            source="Google Jobs",
                            source_category="portal",
                            description=item.get("description") or "",
                            posted_at=posted_at,
                            posted_date_raw=posted_raw,
                            work_mode=work_mode,
                            is_direct_company_link=is_direct,
                        )
                    )
            except Exception:
                continue
        return jobs, SourceStatus(
            name="Google Jobs",
            category="portal",
            status="SUCCESS" if jobs else "EMPTY",
            jobs_fetched=len(jobs),
            message=f"Fetched {len(jobs)} Google Jobs listings via SerpApi.",
            duration_seconds=round(time.monotonic() - t0, 2),
        )

    # Without SERPAPI_KEY, test public Google Jobs search endpoint politely without bypassing CAPTCHA
    try:
        test_url = "https://www.google.com/search?q=AI+Engineer+jobs+in+Bangalore+OR+Hyderabad&ibp=htl;jobs"
        resp = await client.get(test_url, timeout=10.0)
        block = _is_blocked_response(resp.status_code, resp.text)
        if block or "sorry/index" in str(resp.url):
            return [], SourceStatus(
                name="Google Jobs",
                category="portal",
                status="BLOCKED",
                jobs_fetched=0,
                message="Google Jobs requires JS/CAPTCHA verification for automated HTTP clients (set optional SERPAPI_KEY in GitHub Secrets for API access).",
                duration_seconds=round(time.monotonic() - t0, 2),
            )
        jsonld_jobs = _extract_jsonld_job_postings(resp.text, "Google Jobs", test_url)
        return jsonld_jobs, SourceStatus(
            name="Google Jobs",
            category="portal",
            status="SUCCESS" if jsonld_jobs else "EMPTY",
            jobs_fetched=len(jsonld_jobs),
            message=f"Fetched {len(jsonld_jobs)} listings." if jsonld_jobs else "Google Jobs UI rendered dynamically without static JSON-LD (optional SERPAPI_KEY supported).",
            duration_seconds=round(time.monotonic() - t0, 2),
        )
    except Exception as exc:
        return [], SourceStatus(
            name="Google Jobs",
            category="portal",
            status="UNAVAILABLE",
            jobs_fetched=0,
            message=f"Unavailable ({type(exc).__name__})",
            duration_seconds=round(time.monotonic() - t0, 2),
        )


async def fetch_all_portals(
    roles: Optional[List[str]] = None,
    enable_selenium: bool = True,
) -> Tuple[List[JobPosting], List[SourceStatus]]:
    """
    Search across all 10 job portals concurrently/gracefully and return `(jobs, statuses)`.
    """
    all_jobs: List[JobPosting] = []
    statuses: List[SourceStatus] = []

    portal_configs = [
        (
            "Indeed",
            [
                "https://in.indeed.com/jobs?q=AI+Engineer+entry+level&l=India&fromage=7",
                "https://in.indeed.com/jobs?q=Python+Developer+entry+level&l=India&fromage=7",
            ],
        ),
        (
            "Foundit",
            [
                "https://www.foundit.in/srp/results?query=AI+Engineer&locations=Bengaluru%2CHyderabad%2CPune%2CChennai&experienceRanges=0~3",
                "https://www.foundit.in/srp/results?query=Python+Developer&locations=Bengaluru%2CHyderabad%2CPune%2CChennai&experienceRanges=0~3",
            ],
        ),
        (
            "Instahyre",
            [
                "https://www.instahyre.com/python-jobs/",
                "https://www.instahyre.com/machine-learning-jobs/",
                "https://www.instahyre.com/django-jobs/",
                "https://www.instahyre.com/computer-vision-jobs/",
            ],
        ),
        (
            "Wellfound",
            [
                "https://wellfound.com/role/l/artificial-intelligence-engineer/india",
                "https://wellfound.com/role/l/machine-learning-engineer/india",
                "https://wellfound.com/role/l/python-developer/india",
            ],
        ),
        (
            "Cutshort",
            [
                "https://cutshort.io/jobs/artificial-intelligence-jobs",
                "https://cutshort.io/jobs/machine-learning-jobs",
                "https://cutshort.io/jobs/python-jobs",
                "https://cutshort.io/jobs/django-jobs",
                "https://cutshort.io/jobs/fastapi-jobs",
            ],
        ),
        (
            "Glassdoor",
            [
                "https://www.glassdoor.co.in/Job/india-ai-engineer-jobs-SRCH_IL.0,5_IN115_KO6,17.htm?fromAge=7",
                "https://www.glassdoor.co.in/Job/india-python-developer-jobs-SRCH_IL.0,5_IN115_KO6,22.htm?fromAge=7",
            ],
        ),
    ]

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        linkedin_task = asyncio.create_task(fetch_linkedin_jobs(client, roles=roles))
        hirist_task = asyncio.create_task(fetch_hirist_jobs(client))
        google_task = asyncio.create_task(fetch_google_jobs(client))
        generic_tasks = [
            asyncio.create_task(_fetch_generic_portal(client, p_name, p_urls))
            for p_name, p_urls in portal_configs
        ]

        # Run Naukri Selenium in background thread if enabled
        if enable_selenium:
            naukri_future = asyncio.to_thread(_fetch_naukri_sync, roles or PORTAL_SEARCH_ROLES)
        else:
            naukri_future = None

        li_jobs, li_status = await linkedin_task
        all_jobs.extend(li_jobs)
        statuses.append(li_status)

        if naukri_future is not None:
            nk_jobs, nk_status = await naukri_future
            all_jobs.extend(nk_jobs)
            statuses.append(nk_status)

        for task in generic_tasks:
            g_jobs, g_status = await task
            all_jobs.extend(g_jobs)
            statuses.append(g_status)

        hi_jobs, hi_status = await hirist_task
        all_jobs.extend(hi_jobs)
        statuses.append(hi_status)

        gg_jobs, gg_status = await google_task
        all_jobs.extend(gg_jobs)
        statuses.append(gg_status)

    return all_jobs, statuses
