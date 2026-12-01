"""
Strict Job Filtering & Resume Skill Matching Engine (`job_matcher.py`).
Enforces zero-relaxation rules on:
  1. Target Job Roles (13 roles + variations)
  2. Experience (0–3 years ONLY; excludes >3 years & senior/staff titles)
  3. Locations (WFO/Hybrid ONLY in Hyderabad, Bangalore, Pune, Chennai;
     Remote accepted across ALL locations as long as eligible from India)
  4. Posting Date (<= 7 days ONLY; bucketed into 24h, 3d, 7d)
  5. Resume Skill Match %, Matching Skills, and Missing Skills
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple

from config import (
    ALLOWED_ONSITE_CITIES,
    BUCKET_24H_HOURS,
    BUCKET_3D_HOURS,
    BUCKET_7D_HOURS,
    CONFIRMED_RESUME_SKILLS,
    DISALLOWED_ONSITE_CITIES,
    EXCLUDED_TITLE_KEYWORDS,
    FOREIGN_ONLY_INDICATORS,
    HIGH_WEIGHT_SKILLS,
    MAX_EXPERIENCE_YEARS,
    RELATED_ECOSYSTEM_SKILLS,
    ROLE_VARIATIONS,
)
from models import JobPosting, ResumeProfile

CLOSED_JOB_PHRASES = (
    "no longer accepting applications",
    "this job is no longer available",
    "position has been filled",
    "this position is closed",
    "job has expired",
    "this job posting is expired",
    "applications are closed",
)

NON_INDIA_COUNTRIES_AND_REGIONS = (
    "united states",
    "usa",
    "u.s.",
    "u.s.a",
    "canada",
    "united kingdom",
    "uk",
    "england",
    "germany",
    "france",
    "netherlands",
    "spain",
    "poland",
    "ireland",
    "portugal",
    "italy",
    "sweden",
    "switzerland",
    "austria",
    "belgium",
    "australia",
    "new zealand",
    "japan",
    "south korea",
    "korea",
    "singapore",
    "brazil",
    "mexico",
    "argentina",
    "colombia",
    "chile",
    "israel",
    "uae",
    "dubai",
    "saudi arabia",
    "taiwan",
    "philippines",
    "vietnam",
    "indonesia",
    "san francisco",
    "new york",
    "seattle",
    "austin",
    "boston",
    "los angeles",
    "chicago",
    "atlanta",
    "denver",
    "palo alto",
    "mountain view",
    "sunnyvale",
    "menlo park",
    "san jose",
    "toronto",
    "vancouver",
    "london",
    "berlin",
    "munich",
    "paris",
    "amsterdam",
    "dublin",
    "warsaw",
    "tokyo",
    "sydney",
    "melbourne",
    "north america",
    "latin america",
    "latam",
    "emea",
    "europe",
)

INDIAN_CITIES_AND_STATES = (
    "india",
    "hyderabad",
    "secunderabad",
    "bangalore",
    "bengaluru",
    "pune",
    "chennai",
    "mumbai",
    "navi mumbai",
    "thane",
    "delhi",
    "new delhi",
    "ncr",
    "gurgaon",
    "gurugram",
    "noida",
    "kolkata",
    "ahmedabad",
    "kochi",
    "coimbatore",
    "jaipur",
    "indore",
    "chandigarh",
    "trivandrum",
    "thiruvananthapuram",
    "visakhapatnam",
    "bhubaneswar",
    "nagpur",
    "kerala",
    "karnataka",
    "telangana",
    "maharashtra",
    "tamil nadu",
    "haryana",
    "uttar pradesh",
    "gujarat",
    "west bengal",
    "rajasthan",
)


def match_target_role(title: str, description: str) -> Optional[str]:
    """
    Return the best-matching canonical role from the 13 target roles, or None if
    the title belongs to an excluded track or unrelated role.
    """
    if not title:
        return None
    low_title = title.lower().strip()

    # Hard exclusions for senior/management/unrelated tracks
    for bad in EXCLUDED_TITLE_KEYWORDS:
        if bad in low_title:
            return None

    # Direct match against 13 canonical roles and their variations
    for canonical, variations in ROLE_VARIATIONS.items():
        for v in variations:
            if v in low_title:
                return canonical

    # Smart token match on title for compound titles like "Software Engineer - AI/ML" or "Backend Engineer (FastAPI)"
    if re.search(r"\b(genai|gen ai|generative ai)\b", low_title):
        return "Generative AI Developer" if "developer" in low_title else "GenAI Engineer"
    if re.search(r"\bllm\b|\blarge language model\b", low_title):
        return "LLM Engineer"
    if re.search(r"\bmultimodal\b|\bvlm\b|\bvision[- ]language\b", low_title):
        return "Multimodal AI Engineer"
    if re.search(r"\bcomputer vision\b|\bimage processing\b|\bcv engineer\b", low_title):
        return "Computer Vision Engineer"
    if re.search(r"\bnlp\b|\bnatural language\b|\bconversational ai\b", low_title):
        return "NLP Engineer"
    if re.search(r"\bfastapi\b", low_title):
        return "FastAPI Developer"
    if re.search(r"\bdjango\b", low_title):
        return "Django Developer"
    if re.search(r"\bapplied\b.*\b(ai|ml|machine learning)\b", low_title):
        return "Applied AI Engineer"
    if re.search(r"\b(machine learning|ml|deep learning)\b", low_title) and re.search(
        r"\b(engineer|developer|scientist|intern|associate)\b", low_title
    ):
        return "Machine Learning Engineer"
    if re.search(r"\b(ai|artificial intelligence)\b", low_title) and re.search(
        r"\b(engineer|developer|associate|intern|specialist)\b", low_title
    ):
        if "python" in low_title:
            return "Python AI Developer"
        return "AI Engineer"
    if "python" in low_title and re.search(r"\b(developer|engineer|backend|sde|programmer)\b", low_title):
        if re.search(r"\b(ai|ml|llm|genai)\b", low_title):
            return "Python AI Developer"
        return "Python Backend Developer"

    # Generic Backend / SDE 1 role ONLY if description strongly centers on Python/FastAPI/Django/AI
    if re.search(r"\b(backend developer|backend engineer|software engineer i\b|sde[- ]?1\b|sde[- ]?i\b|associate software engineer)\b", low_title):
        low_desc = (description or "")[:2500].lower()
        if any(k in low_desc for k in ("fastapi", "django", "generative ai", "llm", "pytorch")):
            if "fastapi" in low_desc:
                return "FastAPI Developer"
            if "django" in low_desc:
                return "Django Developer"
            if "llm" in low_desc or "generative ai" in low_desc:
                return "AI Engineer"
            return "Python Backend Developer"

    return None


def evaluate_experience(
    title: str,
    experience_raw: str,
    description: str,
) -> Tuple[bool, Optional[float], Optional[float], str]:
    """
    Strictly enforce 0–3 years experience requirement.
    Returns `(is_allowed, min_years, max_years, formatted_experience_label)`.
    """
    low_title = (title or "").lower()
    low_exp = (experience_raw or "").lower()
    low_desc = (description or "").lower()

    # Parse explicit experience_raw field first if available (e.g. "0-2 Yrs", "1 - 3 years", "Entry level")
    range_pattern = re.compile(
        r"(\d+(?:\.\d+)?)\s*(?:-|–|—|to|~)\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)",
        re.IGNORECASE,
    )
    plus_pattern = re.compile(
        r"(?:minimum\s+of\s+|minimum\s+|at\s+least\s+|min\.?\s*)?(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)"
        r"|(?:minimum|at\s+least|min\.?)\s+(\d+(?:\.\d+)?)\s*(?:years?|yrs?)"
        r"|(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\s+of\s+(?:relevant\s+|professional\s+|hands[- ]on\s+|industry\s+|work\s+)?experience",
        re.IGNORECASE,
    )

    # 1. Check Title FIRST for explicit years (e.g. "AI Engineer (5-7 yrs)") or Seniority
    has_senior_title = bool(re.search(r"\b(senior|sr\.?|iii|lead|principal|staff|advisor)\b", low_title))
    if has_senior_title:
        return False, None, None, ""

    m_title_rng = range_pattern.search(low_title)
    if m_title_rng:
        mn, mx = float(m_title_rng.group(1)), float(m_title_rng.group(2))
        if mn > MAX_EXPERIENCE_YEARS or mx > MAX_EXPERIENCE_YEARS:
            return False, mn, mx, ""
        return True, mn, mx, f"{mn:g}–{mx:g} yrs"

    m_title_plus = re.search(r"\b(\d+(?:\.\d+)?)\s*\+\s*(?:years?|yrs?)\b", low_title)
    if m_title_plus:
        val = float(m_title_plus.group(1))
        if val > MAX_EXPERIENCE_YEARS:
            return False, val, val, ""

    # 2. Check explicit `experience_raw` field (strictly 0–3 yrs; allow e.g. 0-3, 1-3, 2-3, exclude >3 max on broad portal tags like 1-6 yrs)
    if low_exp:
        m_rng = range_pattern.search(low_exp)
        if m_rng:
            mn, mx = float(m_rng.group(1)), float(m_rng.group(2))
            if mn > MAX_EXPERIENCE_YEARS or mx > MAX_EXPERIENCE_YEARS:
                return False, mn, mx, ""
            return True, mn, mx, f"{mn:g}–{mx:g} yrs"

        m_single = re.search(r"\b(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b", low_exp)
        if m_single:
            val = float(m_single.group(1))
            if val > MAX_EXPERIENCE_YEARS:
                return False, val, val, ""
            return True, val, max(val, 3.0), f"{val:g}–3 yrs" if val < 3 else "3 yrs"

        if any(k in low_exp for k in ("director", "executive", "mid-senior")):
            return False, None, None, ""

    # 3. Scan JD text for explicit years of experience
    found_ranges: List[Tuple[float, float]] = []
    for m in range_pattern.finditer(low_desc):
        mn, mx = float(m.group(1)), float(m.group(2))
        if mx <= 20:  # ignore company age like "10-50 years in business"
            found_ranges.append((mn, mx))

    found_mins: List[float] = []
    for m in plus_pattern.finditer(low_desc):
        grp = m.group(1) or m.group(2) or m.group(3)
        if grp:
            val = float(grp)
            if val <= 20:
                found_mins.append(val)

    # Reject if JD explicitly demands >3+ years minimum anywhere in requirements
    if any(v > MAX_EXPERIENCE_YEARS for v in found_mins):
        return False, max(found_mins), None, ""

    if found_ranges:
        # Reject if primary qualification range starts > 3 or spans into senior (>4 yrs)
        best_mn, best_mx = min(found_ranges, key=lambda x: x[0])
        if best_mn > MAX_EXPERIENCE_YEARS or best_mx > 4.0:
            return False, best_mn, best_mx, ""
        capped_mx = min(best_mx, MAX_EXPERIENCE_YEARS)
        return True, best_mn, capped_mx, f"{best_mn:g}–{capped_mx:g} yrs"

    if found_mins:
        req_min = max(found_mins)
        if req_min > MAX_EXPERIENCE_YEARS:
            return False, req_min, None, ""
        if req_min == 0:
            return True, 0.0, 1.0, "Fresher (0–1 yr)"
        return True, req_min, 3.0, f"{req_min:g}–3 yrs"

    # 4. If no numeric experience in JD:
    if any(k in low_title or k in low_exp for k in ("intern", "fresher", "trainee", "graduate", "new grad")):
        return True, 0.0, 1.0, "Fresher (0–1 yr)"
    if any(k in low_title or k in low_exp for k in ("junior", "jr", "associate", "entry", "sde 1", "sde-1", "sde i", "engineer i")):
        return True, 0.0, 2.0, "0–2 yrs"

    return True, 0.0, 3.0, "0–3 yrs"


def evaluate_location_and_work_mode(
    location: str,
    work_mode_hint: str,
    title: str,
    description: str,
) -> Tuple[bool, str, str]:
    """
    Enforce Location & Work Mode rules:
      - Remote: Allowed across ALL locations as long as eligible for candidates in India
        (e.g. Remote-India, Remote-Mumbai, Remote-Delhi, Pan-India Remote, Worldwide Remote).
        Excludes US-only / UK-only / EU-only / foreign-restricted remote listings.
      - WFO / Hybrid: Strictly ONLY Hyderabad, Bangalore, Pune, or Chennai.
    Returns `(is_allowed, normalized_location, normalized_work_mode)`.
    """
    raw_loc = (location or "").strip()
    low_loc = raw_loc.lower()
    low_title = (title or "").lower()
    low_desc_head = (description or "")[:2000].lower()
    combined_meta = f"{low_loc} {low_title} {(work_mode_hint or '').lower()}"

    # Detect work mode
    is_remote = (
        work_mode_hint == "Remote"
        or any(k in combined_meta for k in ("remote", "work from home", "wfh", "anywhere"))
    )
    is_hybrid = (
        not is_remote
        and (work_mode_hint == "Hybrid" or "hybrid" in combined_meta or "hybrid work" in low_desc_head)
    )
    work_mode = "Remote" if is_remote else ("Hybrid" if is_hybrid else "WFO")

    # --- Case A: REMOTE (All India locations + Global India-eligible locations accepted) ---
    if work_mode == "Remote":
        # Reject explicit foreign-only restrictions
        for f_ind in FOREIGN_ONLY_INDICATORS:
            if f_ind in combined_meta or f_ind in low_desc_head:
                return False, "", "Remote"

        has_india_signal = any(ind in low_loc or ind in low_title for ind in INDIAN_CITIES_AND_STATES)
        has_india_in_desc = "india" in low_desc_head or "ist " in low_desc_head or "asia" in low_desc_head
        has_global_signal = any(g in low_loc or g in low_title for g in ("worldwide", "global", "anywhere"))
        has_foreign_loc = any(
            re.search(rf"\b{re.escape(c)}\b", low_loc) for c in NON_INDIA_COUNTRIES_AND_REGIONS
        )

        # Check standalone 2-letter US state codes like "Remote, CA" or "Austin, TX" when India isn't mentioned
        if not has_india_signal and re.search(r",\s*(ca|ny|tx|wa|ma|il|fl|va|co|ga|nc|pa|oh|nj|uk|us|eu)\b", raw_loc):
            return False, "", "Remote"

        if has_foreign_loc and not has_india_signal:
            # e.g., "Remote - United States" or "Berlin, Germany (Remote)" without India listed
            return False, "", "Remote"

        if has_india_signal or has_global_signal or (low_loc in ("remote", "anywhere", "work from home", "wfh") and (has_india_in_desc or not has_foreign_loc)):
            # Format clean display location
            matched_target_cities = [
                city for city, aliases in ALLOWED_ONSITE_CITIES.items()
                if any(a in low_loc for a in aliases)
            ]
            if matched_target_cities:
                disp = f"Remote ({', '.join(matched_target_cities)})"
            elif has_india_signal and raw_loc.lower() not in ("remote", "india", "remote, india", "remote - india"):
                disp = f"Remote ({raw_loc})" if "remote" not in low_loc else raw_loc
            elif has_global_signal:
                disp = "Remote (Global / India Eligible)"
            else:
                disp = "Remote (India)"
            return True, disp, "Remote"

        return False, "", "Remote"

    # --- Case B: WFO / HYBRID (Strictly Hyderabad, Bangalore, Pune, Chennai ONLY) ---
    matched_cities: List[str] = []
    for canonical_city, aliases in ALLOWED_ONSITE_CITIES.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", low_loc) for alias in aliases):
            matched_cities.append(canonical_city)

    if matched_cities:
        return True, ", ".join(matched_cities), work_mode

    # If portal returned broad "India" as location, check if JD explicitly specifies one of the 4 cities
    if low_loc in ("india", "unspecified", ""):
        desc_cities: List[str] = []
        for canonical_city, aliases in ALLOWED_ONSITE_CITIES.items():
            if any(re.search(rf"\b{re.escape(alias)}\b", low_desc_head[:800]) for alias in aliases[:2]):
                desc_cities.append(canonical_city)
        # Ensure it's not actually in a disallowed city only
        disallowed_in_desc = any(
            re.search(rf"\b{re.escape(dc)}\b", low_desc_head[:600]) for dc in DISALLOWED_ONSITE_CITIES[:12]
        )
        if desc_cities and not disallowed_in_desc:
            return True, ", ".join(desc_cities), work_mode

    return False, "", work_mode


def evaluate_posting_age(posted_at: Optional[datetime], now_utc: datetime) -> Tuple[bool, str, str]:
    """
    Verify posting is <= 7 days old and assign exclusively to '24h', '3d', or '7d'.
    Returns `(is_allowed, bucket, formatted_posted_date)`.
    """
    if posted_at is None:
        return False, "", ""

    if posted_at.tzinfo is None:
        posted_at = posted_at.replace(tzinfo=timezone.utc)

    age_hours = (now_utc - posted_at).total_seconds() / 3600.0
    # Allow small clock skew (-2h), strictly reject > 168h (7 days)
    if age_hours < -2.0 or age_hours > BUCKET_7D_HOURS:
        return False, "", ""

    age_hours = max(0.0, age_hours)
    date_str = posted_at.strftime("%Y-%m-%d")
    if age_hours <= BUCKET_24H_HOURS:
        hrs = max(1, int(round(age_hours)))
        return True, "24h", f"{date_str} ({hrs}h ago)"
    if age_hours <= BUCKET_3D_HOURS:
        days = max(1, int(age_hours // 24))
        return True, "3d", f"{date_str} ({days}d ago)"
    days = max(3, int(age_hours // 24))
    return True, "7d", f"{date_str} ({days}d ago)"


def calculate_skill_match(
    job: JobPosting,
    resume: ResumeProfile,
) -> Tuple[float, List[str], List[str]]:
    """
    Compare job title + description against confirmed resume skills and related ecosystem skills.
    Never assumes candidate has skills outside `resume.confirmed_skills`.
    Returns `(match_percentage, matching_skills, missing_skills)`.
    """
    confirmed_set: Set[str] = set(resume.confirmed_skills)
    haystack = f"{job.title}\n{job.canonical_role}\n{job.description}"

    all_skill_patterns: Dict[str, List[str]] = {
        **CONFIRMED_RESUME_SKILLS,
        **RELATED_ECOSYSTEM_SKILLS,
    }

    jd_detected_skills: List[str] = []
    for skill_name, patterns in all_skill_patterns.items():
        for pat in patterns:
            if re.search(pat, haystack, flags=re.IGNORECASE):
                jd_detected_skills.append(skill_name)
                break

    matching_skills = [s for s in jd_detected_skills if s in confirmed_set]
    missing_skills = [s for s in jd_detected_skills if s not in confirmed_set]

    # 1. Role alignment score (0 - 30)
    role_score = 28.0 if job.canonical_role else 15.0
    if any(
        phrase in job.title.lower()
        for phrase in ("ai engineer", "genai", "generative ai", "llm", "fastapi", "python", "computer vision", "machine learning", "django", "nlp", "multimodal")
    ):
        role_score = 30.0

    # 2. Skill overlap score (0 - 58)
    if jd_detected_skills:
        total_weight = sum(1.5 if s in HIGH_WEIGHT_SKILLS else 1.0 for s in jd_detected_skills)
        matched_weight = sum(1.5 if s in HIGH_WEIGHT_SKILLS else 1.0 for s in matching_skills)
        ratio = matched_weight / max(total_weight, 1.0)
        # Reward breadth when 4+ confirmed skills explicitly match
        breadth_bonus = min(8.0, len(matching_skills) * 1.6)
        skill_score = min(58.0, (ratio * 52.0) + breadth_bonus)
    else:
        # Short card description without full JD body: infer conservatively from canonical role
        inferred_map = {
            "FastAPI Developer": ["Python", "FastAPI", "REST APIs"],
            "Django Developer": ["Python", "Django", "REST APIs"],
            "Python Backend Developer": ["Python", "REST APIs"],
            "Python AI Developer": ["Python", "Generative AI", "LLMs"],
            "GenAI Engineer": ["Python", "Generative AI", "LLMs"],
            "Generative AI Developer": ["Python", "Generative AI", "LLMs"],
            "LLM Engineer": ["Python", "LLMs", "Prompt Engineering"],
            "Computer Vision Engineer": ["Python", "Computer Vision", "OpenCV"],
            "Multimodal AI Engineer": ["Python", "VLMs", "LLMs"],
            "AI Engineer": ["Python", "Generative AI", "AI Model Integration"],
            "Applied AI Engineer": ["Python", "Generative AI", "AI Model Integration"],
            "Machine Learning Engineer": ["Python", "PyTorch"],
            "NLP Engineer": ["Python", "Transformers", "LLMs"],
        }
        inferred = [s for s in inferred_map.get(job.canonical_role, ["Python"]) if s in confirmed_set]
        matching_skills = inferred
        skill_score = 38.0

    # 3. Experience alignment score (0 - 12) for ~1.2 yrs experience
    exp_score = 10.0
    if job.min_exp_years is not None:
        if job.min_exp_years <= resume.experience_years <= (job.max_exp_years or 3.0):
            exp_score = 12.0
        elif job.min_exp_years <= 2.0:
            exp_score = 10.5
        elif job.min_exp_years <= 3.0:
            exp_score = 8.0

    total = round(min(99.0, max(20.0, role_score + skill_score + exp_score)), 1)
    return total, matching_skills, missing_skills


def filter_and_score_jobs(
    raw_jobs: List[JobPosting],
    resume: ResumeProfile,
    now_utc: Optional[datetime] = None,
) -> List[JobPosting]:
    """
    Apply all strict rules (accepting applications, target role, 0–3 yrs experience,
    4 onsite cities + all-India remote, <= 7 days age) and compute Resume Match %.
    """
    now_utc = now_utc or datetime.now(timezone.utc)
    qualified: List[JobPosting] = []

    for job in raw_jobs:
        if not job.is_accepting_applications:
            continue
        low_desc = (job.description or "").lower()
        if any(phrase in low_desc for phrase in CLOSED_JOB_PHRASES):
            continue

        # 1. Role check
        canonical_role = match_target_role(job.title, job.description)
        if not canonical_role:
            continue
        job.canonical_role = canonical_role

        # 2. Posting date check (<= 7 days)
        date_ok, bucket, formatted_date = evaluate_posting_age(job.posted_at, now_utc)
        if not date_ok:
            continue
        job.age_bucket = bucket
        job.posted_date_raw = formatted_date

        # 3. Location & Remote check
        loc_ok, norm_loc, norm_mode = evaluate_location_and_work_mode(
            job.location,
            job.work_mode,
            job.title,
            job.description,
        )
        if not loc_ok:
            continue
        job.location = norm_loc
        job.work_mode = norm_mode

        # 4. Strict 0–3 years experience check
        exp_ok, min_e, max_e, exp_label = evaluate_experience(
            job.title,
            job.experience_raw,
            job.description,
        )
        if not exp_ok:
            continue
        job.min_exp_years = min_e
        job.max_exp_years = max_e
        job.experience_raw = exp_label

        # 5. Resume Skill Match %
        match_pct, matched_skills, missing_skills = calculate_skill_match(job, resume)
        job.match_percentage = match_pct
        job.matching_skills = matched_skills
        job.missing_skills = missing_skills

        qualified.append(job)

    return qualified
