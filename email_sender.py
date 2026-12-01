"""
SMTP Email Sender (`email_sender.py`).
Sends the daily HTML job digest along with the generated `.xlsx`, `.csv`, and `.md`
report attachments to the user's configured `SEND_TO` inbox(es).
"""

from __future__ import annotations

import mimetypes
import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.encoders import encode_base64
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from config import CANDIDATE_NAME
from models import SearchRunResult

IST = timezone(timedelta(hours=5, minutes=30))


def send_daily_report_email(
    result: SearchRunResult,
    html_body: str,
    attachment_paths: Iterable[str],
    recipient_override: Optional[str] = None,
) -> Tuple[bool, str]:
    """
    Send the HTML report + `.xlsx`/`.csv`/`.md` attachments via Gmail SMTP (or custom SMTP_HOST).
    Reads `EMAIL_USER`, `EMAIL_PASSWORD`, and `SEND_TO` from environment / GitHub Secrets / `.env`.
    Never invents credentials; gracefully reports if credentials are not configured yet.
    """
    email_user = os.environ.get("EMAIL_USER", "").strip()
    email_password = os.environ.get("EMAIL_PASSWORD", "").strip()
    raw_send_to = (recipient_override or os.environ.get("SEND_TO", "")).strip()

    if not email_user or not email_password or not raw_send_to:
        missing = [
            name
            for name, val in [
                ("EMAIL_USER", email_user),
                ("EMAIL_PASSWORD", email_password),
                ("SEND_TO", raw_send_to),
            ]
            if not val
        ]
        return (
            False,
            f"Skipped SMTP send — missing environment secret(s): {', '.join(missing)}. "
            "HTML digest and .xlsx/.csv/.md reports were saved locally.",
        )

    recipients: List[str] = [addr.strip() for addr in raw_send_to.split(",") if addr.strip()]
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "465"))

    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    subject = (
        f"[Job Search {today_ist}] {result.total_new_jobs} New AI/Python Openings "
        f"({len(result.jobs_24h)} in 24h | {result.high_match_count} >=60% Match)"
    )

    msg = MIMEMultipart("mixed")
    msg["From"] = formataddr((f"{CANDIDATE_NAME} Job Bot", email_user))
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject

    alt_part = MIMEMultipart("alternative")
    alt_part.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt_part)

    for file_str in attachment_paths:
        fpath = Path(file_str)
        if not fpath.exists():
            continue
        ctype, _ = mimetypes.guess_type(str(fpath))
        if ctype is None:
            ctype = "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)

        part = MIMEBase(maintype, subtype)
        part.set_payload(fpath.read_bytes())
        encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{fpath.name}"')
        msg.attach(part)

    try:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30) as server:
            server.login(email_user, email_password)
            server.sendmail(email_user, recipients, msg.as_string())
        return True, f"Email digest + attachments sent successfully to {', '.join(recipients)}."
    except Exception as exc:
        return False, f"SMTP send failed ({type(exc).__name__}): {exc}"
