# Automated Daily Job Search System (`job_search`)

An automated daily job discovery, resume-matching, deduplication, and email-digest system designed to run every morning at **9:00 AM IST (`03:30 UTC`)** via **GitHub Actions** (or locally via CLI).

---

## Features

1. **13 Target AI & Python Roles (+ Variations)**:
   - AI Engineer, GenAI Engineer, Generative AI Developer, LLM Engineer, Python Backend Developer, Machine Learning Engineer, FastAPI Developer, Python AI Developer, Django Developer, Computer Vision Engineer, Multimodal AI Engineer, Applied AI Engineer, NLP Engineer.
2. **Strict Hard Filters (Zero Relaxation)**:
   - **Experience**: `0–3 years` ONLY (Freshers, `0–1`, `1–2`, `2–3` yrs). Excludes `>3` years and senior/staff/management tracks.
   - **Locations**:
     - **WFO / Hybrid**: Strictly **Hyderabad**, **Bangalore**, **Pune**, and **Chennai** ONLY.
     - **Remote**: Accepted across **all locations** as long as the role is open to candidates in **India** (excludes US-only / UK-only / EU-only remote roles).
   - **Posting Dates**: Strictly `≤ 7 days`, bucketed without duplicates into:
     - **A. Last 24 Hours** *(Highest Priority)*
     - **B. Last 3 Days**
     - **C. Last 7 Days**
3. **Dual-Layer Discovery**:
   - **Official Company Career Pages (`career_sources.py`)**: Directly queries 120+ company career boards across **Greenhouse, Lever, Ashby, SmartRecruiters, and Workday** for official direct application links and exact original publication dates.
   - **10 Job Portals (`job_sources.py`)**: LinkedIn Jobs, Naukri, Indeed, Foundit, Instahyre, Wellfound, Cutshort, Hirist, Glassdoor, and Google Jobs (strictly respecting website rules—never bypassing logins or CAPTCHAs, and logging portal status transparently).
4. **Resume-Driven Skill Matching (`resume_parser.py` & `job_matcher.py`)**:
   - Parses your actual `.pdf` / `.docx` / `.txt` resume dropped in `resume/` (falling back strictly to `resume/confirmed_profile.json`).
   - Computes **Match %**, **Matching Skills**, and **Missing Skills** (including related skills like RAG, LangChain, LlamaIndex, Vector Databases, Embeddings, Redis, Celery, AWS, Azure without assuming you have them unless confirmed in your resume).
   - Prioritizes openings with **Match % ≥ 60%**.
5. **Persistent Cross-Run Deduplication (`database.py`)**:
   - SQLite (`data/job_search.db`) + Git-synced JSON mirror (`data/seen_jobs_state.json`) so GitHub Actions never emails you the same job twice on consecutive days.
6. **Daily Reports & Email Attachments (`report_generator.py` & `email_sender.py`)**:
   - Generates dated `.xlsx`, `.csv`, `.md`, and `.html` reports in `reports/YYYY-MM-DD/`.
   - Emails the structured HTML digest **with `.xlsx`, `.csv`, and `.md` attached** directly to your inbox.

---

## GitHub Actions Setup (9:00 AM IST Automated Email)

1. Push this repository to GitHub.
2. Open your repository on GitHub → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**, and add:
   - `EMAIL_USER`: Your sender Gmail address (e.g. `yourname@gmail.com`)
   - `EMAIL_PASSWORD`: Your 16-character **Gmail App Password** (Google Account → Security → 2-Step Verification → App passwords)
   - `SEND_TO`: Recipient email address (or comma-separated addresses) where you want to receive the daily report
   - *(Optional)* `SERPAPI_KEY`: Optional SerpApi key if you also want structured Google Jobs API results
3. *(Optional)* Drop your `resume.pdf` or `resume.docx` inside the `resume/` directory and commit it so `resume_parser.py` parses your exact resume document on every run.
4. Go to the **Actions** tab on GitHub:
   - Workflow **`Daily Automated Job Search (9 AM IST)`** (`.github/workflows/daily_job_search.yml`) runs automatically every day at **9:00 AM IST (`30 3 * * *` UTC)**.
   - Click **Run workflow** anytime to trigger an immediate test email!

---

## Local Usage

```bash
pip install -r requirements.txt

# Run search and generate reports locally (without sending email)
python3 main.py --no-email

# Run search and send email (reads .env or env vars, or override recipient via --email)
cp .env.example .env
python3 main.py --email your_email@gmail.com
```

Daily reports are saved in `reports/YYYY-MM-DD/`:
- `job_report_YYYY-MM-DD.xlsx`
- `job_report_YYYY-MM-DD.csv`
- `job_report_YYYY-MM-DD.md`
- `email_digest_YYYY-MM-DD.html`
