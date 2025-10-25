import requests
from bs4 import BeautifulSoup
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from datetime import datetime
import time
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager

YOUR_NAME = "Bathina Ravi kiran"
YOUR_EMAIL = "ravikiranbathina10@gmail.com"
YOUR_EMAIL_PASSWORD = "ruvfvwackzcsjtzq" 
SEND_TO = ["ravikiranbathina10@gmail.com",
           "propardhu07@gmail.com",
           "ahmedshaikvk18@gmail.com",
           "velpulavaraprasad6916@gmail.com"]

job_roles = [
    "Software Developer",
    "Data Analyst",
    "Frontend Developer",
    "Business Analyst"
]

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}

def parse_linkedin_jobs(soup, url):
    jobs = []
    for job_card in soup.select('li[class*=result-card], div[class*=base-card]'):
        try:
            title = job_card.find('h3').get_text(strip=True) if job_card.find('h3') else "N/A"
            company = job_card.find('h4').get_text(strip=True) if job_card.find('h4') else "N/A"
            location = job_card.find('span', {'class': 'job-search-card__location'})
            location = location.get_text(strip=True) if location else "N/A"
            job_link = job_card.find('a', href=True)
            job_link = job_link['href'] if job_link else url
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
    # Try multiple possible selectors for job cards
    job_cards = soup.find_all('article', class_='jobTuple')
    if not job_cards:
        # Alternative selector
        job_cards = soup.find_all('div', class_='srp-jobtuple-wrapper')
    print(f"Found {len(job_cards)} Naukri job cards")
    for job_card in job_cards:
        try:
            # Title - multiple possible selectors
            title_elem = job_card.find('a', class_='title')
            if not title_elem:
                title_elem = job_card.find('a', attrs={'class': lambda x: x and 'title' in x})
            title = title_elem.get_text(strip=True) if title_elem else "N/A"
            # Company - multiple possible selectors
            company_elem = job_card.find('a', class_='subTitle')
            if not company_elem:
                company_elem = job_card.find('a', attrs={'class': lambda x: x and 'comp-name' in x if x else False})
            if not company_elem:
                company_elem = job_card.find('div', class_='comp-name')
            company = company_elem.get_text(strip=True) if company_elem else "N/A"
            # Location
            loc_elem = job_card.find('li', class_='location')
            if not loc_elem:
                loc_elem = job_card.find('span', class_='location')
            location = loc_elem.get_text(strip=True) if loc_elem else "N/A"
            # Job link
            job_link = title_elem['href'] if title_elem and title_elem.has_attr('href') else url
            if job_link and not job_link.startswith('http'):
                job_link = 'https://www.naukri.com' + job_link
            if title != "N/A":  # Only add if we found at least a title
                jobs.append({
                    "source": "Naukri",
                    "title": title,
                    "company": company,
                    "location": location,
                    "apply_link": job_link
                })
        except Exception as e:
            print(f"Naukri parse error: {e}")
            continue
    return jobs

# NEW: Indeed parsing (kept separate; does not alter other sites)
def parse_indeed_jobs(soup, url):
    jobs = []
    # Primary selector Indeed commonly uses
    job_cards = soup.find_all('div', class_='job_seen_beacon')
    if not job_cards:
        # Alternative selectors
        job_cards = soup.find_all('div', attrs={'data-jk': True})
    if not job_cards:
        job_cards = soup.find_all('a', attrs={'data-jk': True})
    print(f"Found {len(job_cards)} Indeed job cards")
    for job_card in job_cards:
        try:
            # Title
            title = "N/A"
            title_elem = job_card.find('h2', class_='jobTitle')
            if title_elem:
                title = title_elem.get_text(strip=True)
            else:
                alt = job_card.find('a', attrs={'data-jk': True})
                if alt:
                    title = alt.get_text(strip=True)
                else:
                    span_t = job_card.find('span', attrs={'title': True})
                    if span_t and span_t.get('title'):
                        title = span_t.get('title')

            # Company
            company_elem = job_card.find('span', class_='companyName') \
                           or job_card.find('a', attrs={'data-testid': 'company-name'}) \
                           or job_card.find('div', class_='companyName')
            company = company_elem.get_text(strip=True) if company_elem else "N/A"

            # Location
            loc_elem = job_card.find('div', class_='companyLocation') \
                      or job_card.find('div', attrs={'data-testid': 'job-location'}) \
                      or job_card.find('span', class_='locationsContainer')
            location = loc_elem.get_text(strip=True) if loc_elem else "N/A"

            # Link
            job_link = None
            if job_card.name == 'a' and job_card.has_attr('href'):
                job_link = job_card['href']
            else:
                link_elem = job_card.find('a', href=True)
                if link_elem:
                    job_link = link_elem['href']
            if job_link and not job_link.startswith('http'):
                job_link = 'https://www.indeed.com' + job_link
            elif not job_link:
                job_link = url

            if title and title != "N/A":
                jobs.append({
                    "source": "Indeed",
                    "title": title,
                    "company": company,
                    "location": location,
                    "apply_link": job_link
                })
        except Exception as e:
            print(f"Indeed parse error: {e}")
            continue
    return jobs

def get_jobs_for_role(role):
    all_jobs = []

    # URLs with role plugged in (DO NOT CHANGE)
    linked_url = f"https://www.linkedin.com/jobs/search/?keywords={role.replace(' ','%20')}&location=India&f_E=1%2C2&f_TPR=r86400&origin=JOB_SEARCH_PAGE_JOB_FILTER&refresh=true"
    naukri_url = f"https://www.naukri.com/{role.replace(' ','-').lower()}-jobs-in-india?exp=0&jobPost=last-1days&remotejobs=1&experience=0&jobAge=1"
    indeed_url = f"https://www.indeed.com/jobs?q={role.replace(' ','+').lower()}&l=India&fromage=1&sc=0kf%3Aattr%28CF3CP%7CCPAHG%7CVDTG7%252COR%29explvl%28ENTRY_LEVEL%29%3B&from=searchOnDesktopSerp"

    # LinkedIn (unchanged)
    try:
        print("  Fetching LinkedIn jobs...")
        resp = requests.get(linked_url, headers=headers, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        linkedin_jobs = parse_linkedin_jobs(soup, linked_url)
        all_jobs += linkedin_jobs
        print(f"  Found {len(linkedin_jobs)} LinkedIn jobs")
    except Exception as e:
        print(f"  Error fetching LinkedIn jobs: {e}")

    # Naukri (Selenium; unchanged)
    try:
        print("  Fetching Naukri jobs...")
        chrome_options = Options()
        chrome_options.add_argument('--headless')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
        driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=chrome_options)
        driver.get(naukri_url)
        time.sleep(5)  # Wait for JS to load
        page_html = driver.page_source
        driver.quit()
        soup = BeautifulSoup(page_html, "html.parser")
        naukri_jobs = parse_naukri_jobs(soup, naukri_url)
        all_jobs += naukri_jobs
        print(f"  Found {len(naukri_jobs)} Naukri jobs")
    except Exception as e:
        print(f"  Error fetching Naukri jobs: {e}")

    # Indeed (Selenium)
    try:
        print("  Fetching Indeed jobs...")
        chrome_options = Options()
        chrome_options.add_argument('--headless')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-blink-features=AutomationControlled')
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        chrome_options.add_experimental_option('useAutomationExtension', False)
        chrome_options.add_argument('user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36')

        driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=chrome_options)
        driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        driver.get(indeed_url)
        time.sleep(7)  # allow dynamic load
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(3)
        page_html = driver.page_source
        driver.quit()

        soup = BeautifulSoup(page_html, "html.parser")
        indeed_jobs = parse_indeed_jobs(soup, indeed_url)
        all_jobs += indeed_jobs
        print(f"  Found {len(indeed_jobs)} Indeed jobs")
    except Exception as e:
        print(f"  Error fetching Indeed jobs: {e}")

    return all_jobs

def deduplicate_jobs(job_list):
    seen = set()
    deduped = []
    for job in job_list:
        uid = job["title"].lower() + "::" + job["company"].lower() + "::" + job["location"].lower()
        if uid not in seen:
            seen.add(uid)
            deduped.append(job)
    return deduped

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
    try:
        server = smtplib.SMTP_SSL('smtp.gmail.com', 465)
        server.login(YOUR_EMAIL, YOUR_EMAIL_PASSWORD)
        server.sendmail(YOUR_EMAIL, SEND_TO, msg.as_string())
        server.quit()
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
        time.sleep(3)  # Be polite between roles

    jobs_unique = deduplicate_jobs(all_jobs)
    today = datetime.today().strftime('%Y-%m-%d')
    subject = f"Your Daily Job Digest - {today}: {len(jobs_unique)} New Roles Found"

    if len(jobs_unique) > 0:
        html = f"<h2>Found {len(jobs_unique)} unique jobs matching your profile today</h2>"
        html += create_html_table(jobs_unique)
    else:
        html = "<p>No jobs found today across LinkedIn, Naukri, and Indeed.</p>"

    send_email(subject, html)
    print(f"\nDone. Total unique jobs found: {len(jobs_unique)}")
