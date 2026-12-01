"""
Resume Parser (`resume_parser.py`).
Reads a candidate's actual resume document (.pdf, .docx, .txt, .md) from `resume/`
as the primary source of truth. Never assumes technologies not present in the resume.
Falls back to `resume/confirmed_profile.json` if no document file is present.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional

from config import (
    CANDIDATE_EXPERIENCE_YEARS,
    CANDIDATE_NAME,
    CONFIRMED_PROFILE_PATH,
    CONFIRMED_RESUME_SKILLS,
    RELATED_ECOSYSTEM_SKILLS,
    RESUME_DIR,
)
from models import ResumeProfile


def _extract_pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages)


def _extract_docx_text(path: Path) -> str:
    import docx

    doc = docx.Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
    return "\n".join(parts)


def _detect_skills_in_text(text: str) -> List[str]:
    """Extract only skills explicitly confirmed in the resume text."""
    confirmed: List[str] = []
    # Check both primary and related skill dictionaries against actual resume text
    all_known = {**CONFIRMED_RESUME_SKILLS, **RELATED_ECOSYSTEM_SKILLS}
    for skill_name, patterns in all_known.items():
        for pattern in patterns:
            if re.search(pattern, text, flags=re.IGNORECASE):
                confirmed.append(skill_name)
                break
    return confirmed


def _detect_experience_years(text: str, default_years: float) -> float:
    """Attempt to parse explicit total years of experience from resume text."""
    patterns = [
        r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)\s+of\s+(?:professional\s+|hands-on\s+)?experience",
        r"experience\s*[:\-]\s*(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            try:
                val = float(m.group(1))
                if 0.0 <= val <= 15.0:
                    return val
            except ValueError:
                pass
    return default_years


def load_resume_profile(explicit_path: Optional[Path] = None) -> ResumeProfile:
    """
    Load and parse the candidate resume.
    Priority:
      1. `explicit_path` if passed via CLI/env
      2. Any `.pdf`, `.docx`, `.txt`, or `.md` inside `resume/` (excluding README)
      3. `resume/confirmed_profile.json`
    """
    RESUME_DIR.mkdir(parents=True, exist_ok=True)

    candidate_files: List[Path] = []
    if explicit_path and explicit_path.exists():
        candidate_files.append(explicit_path)
    else:
        for ext in ("*.pdf", "*.docx", "*.txt", "*.md"):
            for p in sorted(RESUME_DIR.glob(ext)):
                if p.name.lower() not in {"readme.md"}:
                    candidate_files.append(p)

    for doc_path in candidate_files:
        try:
            suffix = doc_path.suffix.lower()
            if suffix == ".pdf":
                raw_text = _extract_pdf_text(doc_path)
            elif suffix == ".docx":
                raw_text = _extract_docx_text(doc_path)
            else:
                raw_text = doc_path.read_text(encoding="utf-8", errors="ignore")

            raw_text = raw_text.strip()
            if len(raw_text) >= 40:
                detected_skills = _detect_skills_in_text(raw_text)
                exp_years = _detect_experience_years(raw_text, CANDIDATE_EXPERIENCE_YEARS)
                if detected_skills:
                    return ResumeProfile(
                        candidate_name=CANDIDATE_NAME,
                        experience_years=exp_years,
                        confirmed_skills=detected_skills,
                        raw_text=raw_text,
                        source_file=str(doc_path.relative_to(RESUME_DIR.parent)),
                    )
        except Exception as exc:
            print(f"[resume_parser] Warning: Could not parse {doc_path}: {exc}")

    # Fallback: strict confirmed_profile.json
    if CONFIRMED_PROFILE_PATH.exists():
        data = json.loads(CONFIRMED_PROFILE_PATH.read_text(encoding="utf-8"))
        skills = list(dict.fromkeys(data.get("confirmed_skills", list(CONFIRMED_RESUME_SKILLS.keys()))))
        return ResumeProfile(
            candidate_name=data.get("candidate_name", CANDIDATE_NAME),
            experience_years=float(data.get("experience_years", CANDIDATE_EXPERIENCE_YEARS)),
            confirmed_skills=skills,
            raw_text=data.get("experience_summary", "") + "\nSkills: " + ", ".join(skills),
            source_file="resume/confirmed_profile.json",
        )

    return ResumeProfile(
        candidate_name=CANDIDATE_NAME,
        experience_years=CANDIDATE_EXPERIENCE_YEARS,
        confirmed_skills=list(CONFIRMED_RESUME_SKILLS.keys()),
        raw_text="Skills: " + ", ".join(CONFIRMED_RESUME_SKILLS.keys()),
        source_file="config.CONFIRMED_RESUME_SKILLS",
    )
