"""
Daily Report Generator (`report_generator.py`).
Generates dated daily reports inside `reports/YYYY-MM-DD/`:
  1. Markdown (`job_report_YYYY-MM-DD.md`)
  2. CSV (`job_report_YYYY-MM-DD.csv`)
  3. Excel (`job_report_YYYY-MM-DD.xlsx`)
  4. Rich HTML Email Digest (`email_digest_YYYY-MM-DD.html`)

Organized strictly into non-overlapping sections:
  A. Jobs posted in the last 24 hours
  B. Jobs posted in the last 3 days
  C. Jobs posted in the last 7 days
Plus Website & Official Career Page Access Status Summary.
"""

from __future__ import annotations

import csv
import html
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from config import CANDIDATE_NAME, PRIORITY_MATCH_THRESHOLD, REPORTS_DIR
from models import JobPosting, SearchRunResult, SourceStatus

IST = timezone(timedelta(hours=5, minutes=30))


def _esc_md(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def _render_md_section(title: str, jobs: List[JobPosting]) -> List[str]:
    lines = [f"## {title} ({len(jobs)} openings)", ""]
    if not jobs:
        lines.append("_No new verified openings in this window matching all strict criteria._")
        lines.append("")
        return lines

    lines.append(
        "| S.No | Job Role | Company | Location | Experience | Posted Date | Work Mode | Match % | Application Link |"
    )
    lines.append("| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |")
    for idx, job in enumerate(jobs, start=1):
        role_txt = f"{_esc_md(job.title)}"
        link_label = "Direct Company Apply" if job.is_direct_company_link else f"Apply ({_esc_md(job.source)})"
        match_badge = f"**{job.match_percentage:.0f}%**" if job.match_percentage >= PRIORITY_MATCH_THRESHOLD else f"{job.match_percentage:.0f}%"
        lines.append(
            f"| {idx} | {role_txt} | {_esc_md(job.company)} | {_esc_md(job.location)} | "
            f"{_esc_md(job.experience_raw)} | {_esc_md(job.posted_date_raw)} | {_esc_md(job.work_mode)} | "
            f"{match_badge} | [{link_label}]({job.apply_url}) |"
        )
    lines.append("")

    # Skill Matching Breakdown sub-list
    lines.append("<details><summary><b>View Skill Match Breakdown (Matching vs Missing Skills)</b></summary>")
    lines.append("")
    for idx, job in enumerate(jobs, start=1):
        matched = ", ".join(job.matching_skills) if job.matching_skills else "Python / Core AI"
        missing = ", ".join(job.missing_skills) if job.missing_skills else "None listed"
        lines.append(
            f"- **#{idx} {_esc_md(job.title)} @ {_esc_md(job.company)}** (`{job.match_percentage:.0f}%` via `{_esc_md(job.source)}`): "
            f"**Matching:** {matched} | **Missing:** {missing}"
        )
    lines.append("")
    lines.append("</details>")
    lines.append("")
    return lines


def generate_markdown_report(result: SearchRunResult, path: Path) -> None:
    lines: List[str] = [
        f"# Daily Automated Job Search Report — {CANDIDATE_NAME}",
        "",
        f"- **Generated At**: `{result.run_timestamp_ist}`",
        f"- **Resume Reference**: `{result.resume_source}`",
        f"- **Raw Listings Scanned**: `{result.total_raw_fetched}`",
        f"- **Qualified (0–3 Yrs | Hyd/Blr/Pune/Chennai + All-India Remote | ≤7 Days)**: `{result.total_after_filters}`",
        f"- **Duplicates Skipped (Cross-Portal & Previous Days)**: `{result.total_duplicates_skipped}`",
        f"- **New Unique Openings Today**: **`{result.total_new_jobs}`** (`{result.high_match_count}` with ≥60% Match)",
        "",
        "---",
        "",
    ]

    lines.extend(_render_md_section("A. Jobs Posted in the Last 24 Hours", result.jobs_24h))
    lines.extend(_render_md_section("B. Jobs Posted in the Last 3 Days", result.jobs_3d))
    lines.extend(_render_md_section("C. Jobs Posted in the Last 7 Days", result.jobs_7d))

    lines.extend(
        [
            "---",
            "",
            "## D. Job Portals & Official Company Career Pages Access Report",
            "",
            "| Source / Portal | Category | Status | Raw Fetched | Qualified Matches | Notes |",
            "| :--- | :--- | :---: | :---: | :---: | :--- |",
        ]
    )
    for st in result.source_statuses:
        lines.append(
            f"| {_esc_md(st.name)} | `{st.category}` | **{st.status}** | {st.jobs_fetched} | "
            f"{st.jobs_matched} | {_esc_md(st.message)} |"
        )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def generate_csv_report(result: SearchRunResult, path: Path) -> None:
    headers = [
        "Section",
        "S.No",
        "Job Role",
        "Canonical Role",
        "Company",
        "Location",
        "Experience",
        "Posted Date",
        "Work Mode",
        "Match %",
        "Application Link",
        "Direct Company Link",
        "Source",
        "Matching Skills",
        "Missing Skills",
    ]
    sections = [
        ("A. Last 24 Hours", result.jobs_24h),
        ("B. Last 3 Days", result.jobs_3d),
        ("C. Last 7 Days", result.jobs_7d),
    ]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for sec_label, jobs in sections:
            for idx, job in enumerate(jobs, start=1):
                writer.writerow(
                    [
                        sec_label,
                        idx,
                        job.title,
                        job.canonical_role,
                        job.company,
                        job.location,
                        job.experience_raw,
                        job.posted_date_raw,
                        job.work_mode,
                        f"{job.match_percentage:.1f}%",
                        job.apply_url,
                        "Yes" if job.is_direct_company_link else "No",
                        job.source,
                        ", ".join(job.matching_skills),
                        ", ".join(job.missing_skills),
                    ]
                )


def _populate_excel_job_sheet(ws, jobs: List[JobPosting], include_bucket_col: bool = False) -> None:
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True, size=11)
    high_match_fill = PatternFill(start_color="E2F0D9", end_color="E2F0D9", fill_type="solid")
    link_font = Font(color="0563C1", underline="single")

    base_cols = [
        "S.No",
        "Job Role",
        "Company",
        "Location",
        "Experience",
        "Posted Date",
        "Work Mode",
        "Match %",
        "Application Link",
        "Matching Skills",
        "Missing Skills",
        "Source",
    ]
    cols = (["Time Window"] + base_cols) if include_bucket_col else base_cols
    ws.append(cols)

    for col_idx in range(1, len(cols) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    bucket_labels = {"24h": "A. Last 24 Hours", "3d": "B. Last 3 Days", "7d": "C. Last 7 Days"}

    for idx, job in enumerate(jobs, start=1):
        row_vals = [
            idx,
            job.title,
            job.company,
            job.location,
            job.experience_raw,
            job.posted_date_raw,
            job.work_mode,
            round(job.match_percentage, 1),
            job.apply_url,
            ", ".join(job.matching_skills),
            ", ".join(job.missing_skills) if job.missing_skills else "None",
            job.source,
        ]
        if include_bucket_col:
            row_vals = [bucket_labels.get(job.age_bucket, job.age_bucket)] + row_vals
        ws.append(row_vals)

        row_num = ws.max_row
        link_col = 10 if include_bucket_col else 9
        match_col = 9 if include_bucket_col else 8

        link_cell = ws.cell(row=row_num, column=link_col)
        link_cell.hyperlink = job.apply_url
        link_cell.font = link_font

        if job.match_percentage >= PRIORITY_MATCH_THRESHOLD:
            ws.cell(row=row_num, column=match_col).fill = high_match_fill
            ws.cell(row=row_num, column=match_col).font = Font(bold=True, color="274E13")

    ws.freeze_panes = "A2"
    widths = [18, 7, 34, 22, 24, 14, 20, 12, 11, 46, 38, 28, 28] if include_bucket_col else [
        7, 34, 22, 24, 14, 20, 12, 11, 46, 38, 28, 28
    ]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def generate_excel_report(result: SearchRunResult, path: Path) -> None:
    wb = Workbook()

    # Sheet 1: All New Jobs Combined
    ws_all = wb.active
    ws_all.title = "All New Jobs"
    combined = result.jobs_24h + result.jobs_3d + result.jobs_7d
    _populate_excel_job_sheet(ws_all, combined, include_bucket_col=True)

    # Sheet 2: A - Last 24 Hours
    ws_24 = wb.create_sheet("A - Last 24 Hours")
    _populate_excel_job_sheet(ws_24, result.jobs_24h)

    # Sheet 3: B - Last 3 Days
    ws_3d = wb.create_sheet("B - Last 3 Days")
    _populate_excel_job_sheet(ws_3d, result.jobs_3d)

    # Sheet 4: C - Last 7 Days
    ws_7d = wb.create_sheet("C - Last 7 Days")
    _populate_excel_job_sheet(ws_7d, result.jobs_7d)

    # Sheet 5: Source Access Summary
    ws_src = wb.create_sheet("Source Access Status")
    src_headers = ["Source / Portal", "Category", "Status", "Raw Fetched", "Qualified Matches", "Duration (s)", "Details"]
    ws_src.append(src_headers)
    hdr_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(src_headers) + 1):
        c = ws_src.cell(row=1, column=col_idx)
        c.fill = hdr_fill
        c.font = hdr_font
    for st in result.source_statuses:
        ws_src.append(
            [
                st.name,
                st.category,
                st.status,
                st.jobs_fetched,
                st.jobs_matched,
                st.duration_seconds,
                st.message,
            ]
        )
    ws_src.freeze_panes = "A2"
    for i, w in enumerate([48, 15, 14, 14, 18, 14, 65], start=1):
        ws_src.column_dimensions[get_column_letter(i)].width = w

    wb.save(str(path))


def render_html_email(result: SearchRunResult) -> str:
    """Build a responsive, executive-ready HTML email digest containing all 3 sections and source health."""

    def _section_html(heading: str, badge_bg: str, jobs: List[JobPosting]) -> str:
        out = [
            f'<h3 style="margin:24px 0 10px;padding:10px 14px;background:{badge_bg};color:#ffffff;'
            f'border-radius:6px;font-family:Arial,sans-serif;font-size:15px;">'
            f"{html.escape(heading)} ({len(jobs)} openings)</h3>"
        ]
        if not jobs:
            out.append(
                '<p style="color:#666;font-size:13px;font-style:italic;margin:6px 0 16px;">'
                "No new verified openings in this time window matching all strict criteria.</p>"
            )
            return "\n".join(out)

        out.append(
            '<table width="100%" cellpadding="7" cellspacing="0" border="1" '
            'style="border-collapse:collapse;border-color:#dde3ea;font-family:Arial,sans-serif;font-size:12.5px;">'
            '<tr style="background:#f1f5f9;color:#1e293b;text-align:left;">'
            "<th>S.No</th><th>Job Role</th><th>Company</th><th>Location</th>"
            "<th>Experience</th><th>Posted Date</th><th>Work Mode</th><th>Match %</th><th>Application Link</th>"
            "</tr>"
        )
        for idx, job in enumerate(jobs, start=1):
            match_bg = "#dcfce7" if job.match_percentage >= PRIORITY_MATCH_THRESHOLD else "#fef9c3"
            match_fg = "#166534" if job.match_percentage >= PRIORITY_MATCH_THRESHOLD else "#854d0e"
            btn_label = "Direct Company Apply" if job.is_direct_company_link else f"Apply ({job.source})"
            btn_bg = "#0f766e" if job.is_direct_company_link else "#2563eb"
            matched_str = ", ".join(job.matching_skills[:8]) if job.matching_skills else "Python"
            missing_str = ", ".join(job.missing_skills[:5]) if job.missing_skills else "None"

            out.append(
                f"<tr>"
                f'<td style="text-align:center;">{idx}</td>'
                f"<td><b>{html.escape(job.title)}</b>"
                f'<div style="font-size:11px;color:#475569;margin-top:3px;">'
                f'<span style="color:#15803d;">&#10003; {html.escape(matched_str)}</span>'
                + (
                    f' &nbsp;|&nbsp; <span style="color:#b45309;">Missing: {html.escape(missing_str)}</span>'
                    if job.missing_skills
                    else ""
                )
                + "</div></td>"
                f"<td>{html.escape(job.company)}</td>"
                f"<td>{html.escape(job.location)}</td>"
                f"<td>{html.escape(job.experience_raw)}</td>"
                f"<td>{html.escape(job.posted_date_raw)}</td>"
                f"<td>{html.escape(job.work_mode)}</td>"
                f'<td style="text-align:center;background:{match_bg};color:{match_fg};font-weight:bold;">'
                f"{job.match_percentage:.0f}%</td>"
                f'<td style="text-align:center;">'
                f'<a href="{html.escape(job.apply_url)}" target="_blank" '
                f'style="display:inline-block;padding:5px 10px;background:{btn_bg};color:#ffffff;'
                f'text-decoration:none;border-radius:4px;font-weight:bold;font-size:11.5px;">'
                f"{html.escape(btn_label)}</a></td>"
                f"</tr>"
            )
        out.append("</table>")
        return "\n".join(out)

    status_rows = []
    for st in result.source_statuses:
        st_color = "#166534" if st.status == "SUCCESS" else ("#b45309" if st.status == "EMPTY" else "#991b1b")
        status_rows.append(
            f"<tr>"
            f"<td>{html.escape(st.name)}</td>"
            f"<td>{html.escape(st.category)}</td>"
            f'<td style="color:{st_color};font-weight:bold;">{html.escape(st.status)}</td>'
            f'<td style="text-align:center;">{st.jobs_fetched}</td>'
            f'<td style="text-align:center;">{st.jobs_matched}</td>'
            f"<td>{html.escape(st.message)}</td>"
            f"</tr>"
        )

    body = f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:18px;background:#f8fafc;font-family:Arial,sans-serif;color:#0f172a;">
  <div style="max-width:1120px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;padding:22px;">
    <h2 style="margin:0 0 6px;color:#0f172a;">Daily Automated AI &amp; Python Job Digest — {html.escape(CANDIDATE_NAME)}</h2>
    <p style="margin:0 0 16px;color:#475569;font-size:13px;">
      Run Time: <b>{html.escape(result.run_timestamp_ist)}</b> &nbsp;|&nbsp;
      Criteria: <b>0–3 Yrs Exp</b> &bull; <b>Hyderabad, Bangalore, Pune, Chennai (WFO/Hybrid) + All-India Eligible Remote</b> &bull; <b>Posted &le; 7 Days</b>
    </p>

    <table width="100%" cellpadding="10" cellspacing="0" style="background:#f1f5f9;border-radius:8px;margin-bottom:18px;font-size:13px;">
      <tr>
        <td><b>New Unique Jobs:</b> {result.total_new_jobs}</td>
        <td><b>High Match (&ge;60%):</b> <span style="color:#166534;font-weight:bold;">{result.high_match_count}</span></td>
        <td><b>Last 24h:</b> {len(result.jobs_24h)}</td>
        <td><b>Last 3 Days:</b> {len(result.jobs_3d)}</td>
        <td><b>Last 7 Days:</b> {len(result.jobs_7d)}</td>
        <td><b>Duplicates Skipped:</b> {result.total_duplicates_skipped}</td>
      </tr>
    </table>

    <p style="font-size:12.5px;color:#334155;margin:0 0 12px;">
      <i>Attached to this email: full Excel workbook (<b>.xlsx</b>), CSV (<b>.csv</b>), and Markdown (<b>.md</b>) reports.</i>
    </p>

    {_section_html("A. Jobs Posted in the Last 24 Hours (Top Priority)", "#0f766e", result.jobs_24h)}
    {_section_html("B. Jobs Posted in the Last 3 Days", "#1d4ed8", result.jobs_3d)}
    {_section_html("C. Jobs Posted in the Last 7 Days", "#4338ca", result.jobs_7d)}

    <h3 style="margin:28px 0 10px;font-size:14px;color:#334155;">D. Portals &amp; Official Company Career Pages Searched</h3>
    <table width="100%" cellpadding="6" cellspacing="0" border="1" style="border-collapse:collapse;border-color:#e2e8f0;font-size:11.5px;">
      <tr style="background:#f8fafc;text-align:left;">
        <th>Source</th><th>Type</th><th>Status</th><th>Fetched</th><th>Matched</th><th>Details</th>
      </tr>
      {"".join(status_rows)}
    </table>
  </div>
</body>
</html>"""
    return body


def generate_all_reports(result: SearchRunResult, date_override: str = "") -> Dict[str, str]:
    """
    Write `.md`, `.csv`, `.xlsx`, and `.html` reports inside `reports/YYYY-MM-DD/`
    and attach their paths to `result.report_paths`.
    """
    date_str = date_override or datetime.now(IST).strftime("%Y-%m-%d")
    day_dir = REPORTS_DIR / date_str
    day_dir.mkdir(parents=True, exist_ok=True)

    md_path = day_dir / f"job_report_{date_str}.md"
    csv_path = day_dir / f"job_report_{date_str}.csv"
    xlsx_path = day_dir / f"job_report_{date_str}.xlsx"
    html_path = day_dir / f"email_digest_{date_str}.html"

    generate_markdown_report(result, md_path)
    generate_csv_report(result, csv_path)
    generate_excel_report(result, xlsx_path)
    html_body = render_html_email(result)
    html_path.write_text(html_body, encoding="utf-8")

    paths = {
        "markdown": str(md_path),
        "csv": str(csv_path),
        "excel": str(xlsx_path),
        "html": str(html_path),
    }
    result.report_paths = paths
    return paths
