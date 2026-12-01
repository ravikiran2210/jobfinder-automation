"""
Main CLI Entrypoint (`main.py`) for the Automated Daily Job Search System (`job_search`).
Usage examples:
  python3 main.py                           # Full daily search + reports + email (if secrets set)
  python3 main.py --email you@gmail.com     # Override recipient email address
  python3 main.py --no-email                # Generate .xlsx, .csv, .md, and .html locally only
  python3 main.py --test-dedup              # Run duplicate-detection self-test
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from database import JobDatabase
from email_sender import send_daily_report_email
from job_search import run_daily_job_search
from report_generator import generate_all_reports, render_html_email
from resume_parser import load_resume_profile


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="job_search",
        description="Automated Daily AI & Python Job Search System (0–3 Yrs | 4 Cities + All-India Remote | <=7d)",
    )
    parser.add_argument(
        "--resume",
        type=str,
        default="",
        help="Optional explicit path to resume file (.pdf, .docx, .txt, .md)",
    )
    parser.add_argument(
        "--email",
        type=str,
        default="",
        help="Optional recipient email address(es), comma-separated (overrides SEND_TO env var)",
    )
    parser.add_argument(
        "--no-email",
        action="store_true",
        help="Skip sending SMTP email even if EMAIL_USER/EMAIL_PASSWORD are set",
    )
    parser.add_argument(
        "--no-selenium",
        action="store_true",
        help="Disable headless Chrome Selenium scrapers (HTTP/API sources only)",
    )
    parser.add_argument(
        "--skip-link-verify",
        action="store_true",
        help="Skip live HTTP verification of matched job application links",
    )
    parser.add_argument(
        "--dry-run-db",
        action="store_true",
        help="Do not persist newly discovered jobs into seen_jobs storage",
    )
    return parser.parse_args()


async def async_main() -> int:
    args = parse_args()

    print("=" * 78)
    print("  AUTOMATED DAILY JOB SEARCH SYSTEM (job_search)")
    print("=" * 78)

    resume_path = Path(args.resume).expanduser().resolve() if args.resume else None
    resume = load_resume_profile(explicit_path=resume_path)
    print(f"[1/4] Loaded Resume Profile: {resume.candidate_name} ({resume.experience_years} yrs exp)")
    print(f"      Source: {resume.source_file} | Confirmed Skills: {len(resume.confirmed_skills)}")

    db = JobDatabase()
    seen_uids, _ = db.get_seen_sets()
    print(f"[2/4] Connected Persistent Storage: {len(seen_uids)} previously tracked job openings.")
    print("      Searching 10 Job Portals + 120+ Official Company Career Pages...")

    result = await run_daily_job_search(
        resume=resume,
        db=db,
        enable_selenium=not args.no_selenium,
        verify_links=not args.skip_link_verify,
        persist_seen=not args.dry_run_db,
    )

    print(f"\n[3/4] Search & Strict Filtering Complete ({result.run_timestamp_ist}):")
    print(f"      - Raw Listings Fetched         : {result.total_raw_fetched}")
    print(f"      - Qualified After Hard Filters : {result.total_after_filters}")
    print(f"      - Duplicates Skipped           : {result.total_duplicates_skipped}")
    print(f"      - New Unique Openings Today    : {result.total_new_jobs}")
    print(f"        * A. Last 24 Hours           : {len(result.jobs_24h)}")
    print(f"        * B. Last 3 Days             : {len(result.jobs_3d)}")
    print(f"        * C. Last 7 Days             : {len(result.jobs_7d)}")
    print(f"        * High Match (>= 60%)        : {result.high_match_count}")

    paths = generate_all_reports(result)
    print("\n      Generated Daily Reports:")
    for fmt, p in paths.items():
        print(f"        - {fmt.upper():8s}: {p}")

    print("\n      Source Access Summary:")
    for st in result.source_statuses:
        print(f"        - [{st.status:7s}] {st.name}: {st.jobs_fetched} raw, {st.jobs_matched} matched ({st.message})")

    if args.no_email:
        print("\n[4/4] Email Delivery: Skipped (--no-email flag set).")
    else:
        html_body = Path(paths["html"]).read_text(encoding="utf-8")
        attachments = [paths["excel"], paths["csv"], paths["markdown"]]
        sent, msg = send_daily_report_email(
            result=result,
            html_body=html_body,
            attachment_paths=attachments,
            recipient_override=args.email or None,
        )
        status_tag = "SENT" if sent else "INFO"
        print(f"\n[4/4] Email Delivery [{status_tag}]: {msg}")

    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(async_main()))
