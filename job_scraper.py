import requests
from bs4 import BeautifulSoup
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from urllib.parse import quote
from datetime import datetime, timedelta
import time
import json
import os

# Load .env for local runs (GitHub Actions injects secrets as real env vars)
_env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env_path):
    with open(_env_path) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip())
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

YOUR_NAME = "Bathina Ravi kiran"
YOUR_EMAIL = os.environ["SENDER_EMAIL"]
YOUR_EMAIL_PASSWORD = os.environ["SENDER_PASSWORD"]
SEND_TO = [addr.strip() for addr in os.environ["RECIPIENT_EMAILS"].split(",")]

job_roles = [
    "Software Engineer",
    "Software Developer",
    "SDE",
    "Frontend Developer",
    "Backend Developer",
    "Full Stack Developer",
    "Java Developer",
    "Python Developer",
    "React Developer",
    "Node.js Developer",
    "DevOps Engineer",
    "Cloud Engineer",
    "Data Analyst",
    "Data Engineer",
    "Data Scientist",
    "Machine Learning Engineer",
    "AI Engineer",
    "QA Engineer",
    "Automation Tester",
    "IT Support Engineer",
    "Business Analyst"
]

# Fix #5: modern Chrome UA — Chrome 91 was an obvious bot signal
MODERN_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
             "AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/131.0.0.0 Safari/537.36")

headers = {
    "User-Agent": MODERN_UA,
    "Accept-Language": "en-US,en;q=0.9",
}

# Fix #11: persistence file for jobs we've already emailed
SEEN_JOBS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen_jobs.json")
SEEN_JOBS_TTL_DAYS = 30


def build_chrome_driver():
    """Factored-out driver builder so we don't duplicate options and so every caller
    gets the same anti-detection setup."""
    opts = Options()
    opts.add_argument('--headless=new')
    opts.add_argument('--no-sandbox')
    opts.add_argument('--disable-dev-shm-usage')
    opts.add_argument('--disable-blink-features=AutomationControlled')
    opts.add_argument('--window-size=1920,1080')
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option('useAutomationExtension', False)
    opts.add_argument(f'user-agent={MODERN_UA}')
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
    return driver


def parse_linkedin_jobs(soup, url):
    jobs = []
    # Guest API returns <li> cards with base-search-card class
    cards = soup.select('li div.base-search-card, div.base-card, li[class*=result-card]')
    for job_card in cards:
        try:
            t = job_card.select_one('h3.base-search-card__title') or job_card.find('h3')
            title = t.get_text(strip=True) if t else "N/A"

            c = job_card.select_one('h4.base-search-card__subtitle') or job_card.find('h4')
            company = c.get_text(strip=True) if c else "N/A"

            loc = job_card.select_one('span.job-search-card__location')
            location = loc.get_text(strip=True) if loc else "N/A"

            link_elem = job_card.select_one('a.base-card__full-link') or job_card.find('a', href=True)
            job_link = link_elem['href'].strip() if link_elem and link_elem.has_attr('href') else url

            # Fix #9: skip cards we couldn't parse — dedup would otherwise collapse them all
            if title == "N/A":
                continue

            jobs.append({
                "source": "LinkedIn",
                "title": title,
                "company": company,
                "location": location,
                "apply_link": job_link
            })
        except Exception:
            continue
    return jobs


def parse_naukri_jobs(soup, url):
    jobs = []
    job_cards = soup.find_all('article', class_='jobTuple')
    if not job_cards:
        job_cards = soup.find_all('div', class_='srp-jobtuple-wrapper')
    for job_card in job_cards:
        try:
            title_elem = job_card.find('a', class_='title')
            if not title_elem:
                title_elem = job_card.find('a', attrs={'class': lambda x: x and 'title' in x})
            title = title_elem.get_text(strip=True) if title_elem else "N/A"

            company_elem = job_card.find('a', class_='subTitle')
            if not company_elem:
                company_elem = job_card.find('a', attrs={'class': lambda x: x and 'comp-name' in x if x else False})
            if not company_elem:
                company_elem = job_card.find('div', class_='comp-name')
            company = company_elem.get_text(strip=True) if company_elem else "N/A"

            # Naukri location: current class is `locWdth` (the visible text span);
            # `loc-wrap` is the wrapper that includes the icon. Old `li.location`
            # / `span.location` no longer exist in the markup.
            loc_elem = (job_card.select_one('span.locWdth')
                        or job_card.select_one('span.loc-wrap')
                        or job_card.find('li', class_='location')
                        or job_card.find('span', class_='location'))
            location = loc_elem.get_text(strip=True) if loc_elem else "N/A"

            job_link = title_elem['href'] if title_elem and title_elem.has_attr('href') else url
            if job_link and job_link.startswith('//'):
                job_link = 'https:' + job_link
            elif job_link and not job_link.startswith('http'):
                job_link = 'https://www.naukri.com' + job_link

            if title != "N/A":
                jobs.append({
                    "source": "Naukri",
                    "title": title,
                    "company": company,
                    "location": location,
                    "apply_link": job_link
                })
        except Exception as e:
            print(f"  Naukri parse error: {e}")
            continue
    return jobs


def parse_indeed_jobs(soup, url):
    """Fix #6: Indeed redesigned its markup. The old job_seen_beacon + jobTitle/companyName
    classes are gone in most regions; current pages use data-testid attributes and
    span[id^=jobTitle-]. We try several selectors so the parser survives small layout
    changes."""
    jobs = []

    # Pick ONE container per job. job_seen_beacon is the modern wrapper; if that's
    # missing fall back to slider_item, then to anchors with data-jk. Trying all of
    # them at once (as we used to) iterates the same job 2-3x because these
    # selectors nest inside each other.
    job_cards = soup.select('div.job_seen_beacon')
    if not job_cards:
        job_cards = soup.select('div[data-testid="slider_item"]')
    if not job_cards:
        job_cards = soup.select('li div.cardOutline')
    if not job_cards:
        job_cards = soup.find_all('a', attrs={'data-jk': True})

    for job_card in job_cards:
        try:
            # --- Title ---
            title = "N/A"
            # Newer layout: span with id starting jobTitle-
            t_span = job_card.select_one('span[id^="jobTitle-"]')
            if t_span:
                # Fix #10: strip the span[title] fallback
                title = (t_span.get('title') or t_span.get_text() or "").strip()
            if title in ("", "N/A"):
                t_span = job_card.select_one('h2.jobTitle span[title]')
                if t_span:
                    title = (t_span.get('title') or t_span.get_text() or "").strip()
            if title in ("", "N/A"):
                t_a = job_card.find('a', attrs={'data-jk': True})
                if t_a:
                    title = t_a.get_text(strip=True) or "N/A"

            # --- Company ---
            company_elem = (job_card.select_one('[data-testid="company-name"]')
                            or job_card.select_one('span.companyName')
                            or job_card.select_one('div.companyName'))
            company = company_elem.get_text(strip=True) if company_elem else "N/A"

            # --- Location ---
            loc_elem = (job_card.select_one('[data-testid="text-location"]')
                        or job_card.select_one('[data-testid="job-location"]')
                        or job_card.select_one('div.companyLocation'))
            location = loc_elem.get_text(strip=True) if loc_elem else "N/A"

            # --- Link ---
            job_link = None
            if job_card.name == 'a' and job_card.has_attr('href'):
                job_link = job_card['href']
            else:
                link_elem = job_card.find('a', attrs={'data-jk': True}) or job_card.find('a', href=True)
                if link_elem and link_elem.get('href'):
                    job_link = link_elem['href']
            if job_link and job_link.startswith('//'):
                job_link = 'https:' + job_link
            elif job_link and not job_link.startswith('http'):
                job_link = 'https://www.indeed.com' + job_link
            elif not job_link:
                job_link = url

            # Fix #9: drop unparseable rows so dedup doesn't collapse them into one N/A entry
            if title and title not in ("", "N/A"):
                jobs.append({
                    "source": "Indeed",
                    "title": title,
                    "company": company,
                    "location": location,
                    "apply_link": job_link
                })
        except Exception as e:
            print(f"  Indeed parse error: {e}")
            continue
    return jobs


def get_jobs_for_role(role):
    all_jobs = []

    # Filters we want everywhere: 0 yrs experience / entry level, posted in last 24h,
    # location India (each site's default "India" search already returns remote-India
    # listings, so no extra remote filter needed).

    # LinkedIn guest API. Params:
    #   f_E=1,2     -> Internship + Entry level
    #   f_TPR=r86400 -> posted in last 86400s (24h)
    #   f_WT=1,2,3  -> work types: On-site + Remote + Hybrid (explicit)
    # The endpoint returns ~10 cards per call, paginated by `start=`. We loop
    # below until a page is empty so we collect ALL jobs in the 24h window.
    linkedin_base = (
        "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
        f"?keywords={quote(role)}&location=India"
        "&f_E=1%2C2&f_TPR=r86400&f_WT=1%2C2%2C3"
    )

    # Naukri base. Pagination is path-based: /<slug>-jobs-in-india-2, -3, ...
    #   experience=0 -> 0 years (fresher)
    #   jobAge=1     -> posted within last 1 day
    naukri_slug = f"{role.replace(' ', '-').lower()}-jobs-in-india"

    def naukri_page_url(page_idx):  # page_idx is 0-based
        suffix = "" if page_idx == 0 else f"-{page_idx + 1}"
        return f"https://www.naukri.com/{naukri_slug}{suffix}?experience=0&jobAge=1"

    # Indeed India. Paginated by `start` (+10 per page). "entry level" baked into
    # the query — the old sc=0kf:attr(...) codes rotated and Indeed silently
    # ignored them, so this is what actually narrows results.
    def indeed_page_url(page_idx):
        return ("https://in.indeed.com/jobs"
                f"?q={quote(role + ' entry level')}"
                f"&l=India&fromage=1&sort=date&radius=25&start={page_idx * 10}")

    # ---------------- LinkedIn (paginated) ----------------
    # Loop start=0, 10, 20, ... until a page returns 0 cards. Safety cap stops us
    # if LinkedIn ever starts looping or rate-limiting silently.
    try:
        print("  Fetching LinkedIn jobs (paginating)...")
        linkedin_jobs = []
        start = 0
        page = 0
        MAX_PAGES = 100  # 100 * 10 = 1000 jobs/role hard ceiling
        EMPTY_STREAK_LIMIT = 2  # tolerate 1 spurious empty page before giving up
        empty_streak = 0
        while page < MAX_PAGES:
            page_url = f"{linkedin_base}&start={start}"
            try:
                resp = requests.get(page_url, headers=headers, timeout=20)
            except Exception as e:
                print(f"    page {page} request failed: {e}")
                break
            if resp.status_code == 429:
                print(f"    LinkedIn rate-limited (HTTP 429) at start={start}; stopping")
                break
            if resp.status_code != 200:
                print(f"    LinkedIn HTTP {resp.status_code} at start={start}; stopping")
                break
            soup = BeautifulSoup(resp.text, "html.parser")
            page_jobs = parse_linkedin_jobs(soup, page_url)
            if not page_jobs:
                empty_streak += 1
                if empty_streak >= EMPTY_STREAK_LIMIT:
                    break
            else:
                empty_streak = 0
                linkedin_jobs += page_jobs
            start += 10
            page += 1
            time.sleep(0.6)  # be polite, avoid rate limits
        all_jobs += linkedin_jobs
        print(f"  Found {len(linkedin_jobs)} LinkedIn jobs across {page} pages")
    except Exception as e:
        print(f"  Error fetching LinkedIn jobs: {e}")

    # ---------------- Naukri (paginated) ----------------
    # Reuse one driver across pages; new-uid stopping so we bail when Naukri loops
    # us back to the last page (which it does when we run past the result set).
    driver = None
    try:
        print("  Fetching Naukri jobs (paginating)...")
        driver = build_chrome_driver()
        naukri_jobs = []
        seen_uids = set()
        empty_streak = 0
        MAX_PAGES_NAUKRI = 30  # ~600 jobs hard ceiling
        EMPTY_LIMIT = 2
        page = 0
        for page in range(MAX_PAGES_NAUKRI):
            url = naukri_page_url(page)
            try:
                driver.get(url)
                try:
                    WebDriverWait(driver, 15).until(
                        EC.presence_of_element_located(
                            (By.CSS_SELECTOR, 'div.srp-jobtuple-wrapper, article.jobTuple')
                        )
                    )
                except Exception:
                    pass
                time.sleep(1.5)
                soup = BeautifulSoup(driver.page_source, "html.parser")
                page_jobs = parse_naukri_jobs(soup, url)
            except Exception as e:
                print(f"    Naukri page {page + 1} error: {e}")
                break
            new_on_page = []
            for j in page_jobs:
                u = job_uid(j)
                if u not in seen_uids:
                    seen_uids.add(u)
                    new_on_page.append(j)
            print(f"    Naukri page {page + 1}: +{len(new_on_page)} new")
            if not new_on_page:
                empty_streak += 1
                if empty_streak >= EMPTY_LIMIT:
                    break
            else:
                empty_streak = 0
                naukri_jobs += new_on_page
        all_jobs += naukri_jobs
        print(f"  Found {len(naukri_jobs)} Naukri jobs across {page + 1} pages")
    except Exception as e:
        print(f"  Error fetching Naukri jobs: {e}")
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

    # ---------------- Indeed (paginated) ----------------
    driver = None
    try:
        print("  Fetching Indeed jobs (paginating)...")
        driver = build_chrome_driver()
        indeed_jobs = []
        seen_uids = set()
        empty_streak = 0
        MAX_PAGES_INDEED = 30  # ~300+ jobs ceiling (Indeed page size varies)
        EMPTY_LIMIT = 2
        page = 0
        for page in range(MAX_PAGES_INDEED):
            url = indeed_page_url(page)
            try:
                driver.get(url)
                try:
                    WebDriverWait(driver, 20).until(
                        EC.presence_of_element_located(
                            (By.CSS_SELECTOR, 'div.job_seen_beacon, a[data-jk], td.resultContent')
                        )
                    )
                except Exception:
                    pass
                driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                time.sleep(1.5)
                soup = BeautifulSoup(driver.page_source, "html.parser")
                page_jobs = parse_indeed_jobs(soup, url)
            except Exception as e:
                print(f"    Indeed page {page + 1} error: {e}")
                break
            new_on_page = []
            for j in page_jobs:
                u = job_uid(j)
                if u not in seen_uids:
                    seen_uids.add(u)
                    new_on_page.append(j)
            print(f"    Indeed page {page + 1}: +{len(new_on_page)} new")
            if not new_on_page:
                empty_streak += 1
                if empty_streak >= EMPTY_LIMIT:
                    break
            else:
                empty_streak = 0
                indeed_jobs += new_on_page
        all_jobs += indeed_jobs
        print(f"  Found {len(indeed_jobs)} Indeed jobs across {page + 1} pages")
    except Exception as e:
        print(f"  Error fetching Indeed jobs: {e}")
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

    return all_jobs


def job_uid(job):
    return f"{job['title'].lower()}::{job['company'].lower()}::{job['location'].lower()}"


def deduplicate_jobs(job_list):
    """Fix #9: also drop rows whose title is N/A — otherwise every failed parse from
    every site collapses into a single 'N/A::N/A::N/A' entry and we'd email that."""
    seen = set()
    deduped = []
    for job in job_list:
        if not job.get("title") or job["title"] == "N/A":
            continue
        uid = job_uid(job)
        if uid not in seen:
            seen.add(uid)
            deduped.append(job)
    return deduped


# ---------------- Fix #11: persist jobs across runs ----------------
def load_seen_jobs():
    if not os.path.exists(SEEN_JOBS_FILE):
        return {}
    try:
        with open(SEEN_JOBS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"Could not read {SEEN_JOBS_FILE}: {e} — starting fresh.")
        return {}


def save_seen_jobs(seen):
    # Prune anything older than the TTL so the file doesn't grow forever
    cutoff = (datetime.today() - timedelta(days=SEEN_JOBS_TTL_DAYS)).strftime("%Y-%m-%d")
    pruned = {uid: d for uid, d in seen.items() if d >= cutoff}
    try:
        with open(SEEN_JOBS_FILE, "w", encoding="utf-8") as f:
            json.dump(pruned, f, indent=2)
    except Exception as e:
        print(f"Could not write {SEEN_JOBS_FILE}: {e}")


def filter_new_jobs(jobs, seen):
    """Return only jobs we haven't emailed before, and mark them seen with today's date."""
    today = datetime.today().strftime("%Y-%m-%d")
    new_jobs = []
    for job in jobs:
        uid = job_uid(job)
        if uid not in seen:
            seen[uid] = today
            new_jobs.append(job)
    return new_jobs


def create_html_table(jobs):
    html = """<table border="1" cellpadding="8" cellspacing="0" style="border-collapse: collapse; width: 100%;">
    <tr style="background-color: #4CAF50; color: white;">
        <th>Company</th><th>Role</th><th>Location</th><th>Apply Link</th><th>Source</th>
    </tr>"""
    for job in jobs:
        html += f"""<tr>
        <td>{job['company']}</td>
        <td>{job['title']}</td>
        <td>{job['location']}</td>
        <td><a href="{job['apply_link']}" style="color: blue;">Apply Now</a></td>
        <td>{job['source']}</td>
        </tr>"""
    html += "</table>"
    return html


def send_email(subject, html_body):
    msg = MIMEMultipart()
    msg['From'] = formataddr((YOUR_NAME, YOUR_EMAIL))
    msg['To'] = ", ".join(SEND_TO)
    msg['Subject'] = subject
    msg.attach(MIMEText(html_body, "html"))

    # Fix #8: context manager guarantees the SMTP connection is closed even if
    # login/sendmail raises (the old code skipped server.quit() on error).
    try:
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
            server.login(YOUR_EMAIL, YOUR_EMAIL_PASSWORD)
            server.sendmail(YOUR_EMAIL, SEND_TO, msg.as_string())
        print("\nEmails sent successfully!")
    except Exception as e:
        print(f"\nFailed to send email: {e}")


if __name__ == "__main__":
    print("Starting job search across LinkedIn, Naukri, and Indeed...\n")
    all_jobs = []
    for role in job_roles:
        print(f"=== Searching jobs for: {role} ===")
        jobs = get_jobs_for_role(role)
        all_jobs += jobs
        time.sleep(3)

    jobs_unique = deduplicate_jobs(all_jobs)

    # Fix #11: only email roles we haven't sent before
    seen = load_seen_jobs()
    new_jobs = filter_new_jobs(jobs_unique, seen)
    save_seen_jobs(seen)

    today = datetime.today().strftime('%Y-%m-%d')
    subject = f"Your Daily Job Digest - {today}: {len(new_jobs)} New Roles Found"

    if len(new_jobs) > 0:
        html = f"<h2>Found {len(new_jobs)} new jobs matching your profile today</h2>"
        html += f"<p style='color:#666;'>({len(jobs_unique)} total listings scraped, "
        html += f"{len(jobs_unique) - len(new_jobs)} already sent in the last {SEEN_JOBS_TTL_DAYS} days)</p>"
        html += create_html_table(new_jobs)
    else:
        html = (f"<p>No <b>new</b> jobs today across LinkedIn, Naukri, and Indeed. "
                f"({len(jobs_unique)} listings scraped but all were already emailed within "
                f"the last {SEEN_JOBS_TTL_DAYS} days.)</p>")

    send_email(subject, html)
    print(f"\nDone. Total scraped: {len(jobs_unique)} | New this run: {len(new_jobs)}")
