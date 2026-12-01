"""
Central configuration for the Automated Daily Job Search System (`job_search`).
All strict filtering parameters, target roles, skill taxonomies, portal settings,
and official company career page registries live here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Tuple

BASE_DIR = Path(__file__).resolve().parent
RESUME_DIR = BASE_DIR / "resume"
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
DB_PATH = DATA_DIR / "job_search.db"
CONFIRMED_PROFILE_PATH = RESUME_DIR / "confirmed_profile.json"

# Load local .env if present (GitHub Actions injects secrets directly via env vars)
_ENV_FILE = BASE_DIR / ".env"
if _ENV_FILE.exists():
    for _raw_line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        _line = _raw_line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _key, _val = _line.split("=", 1)
            os.environ.setdefault(_key.strip(), _val.strip().strip('"').strip("'"))

CANDIDATE_NAME = os.environ.get("CANDIDATE_NAME", "Bathina Ravi Kiran")
CANDIDATE_EXPERIENCE_YEARS = float(os.environ.get("CANDIDATE_EXPERIENCE_YEARS", "1.2"))

# Strict experience window: ONLY 0 to 3 years
MIN_EXPERIENCE_YEARS = 0.0
MAX_EXPERIENCE_YEARS = 3.0

# Strict posting age window: NEVER older than 7 days (168 hours)
MAX_POSTING_AGE_DAYS = 7
BUCKET_24H_HOURS = 24.0
BUCKET_3D_HOURS = 72.0
BUCKET_7D_HOURS = 168.0

# Prioritization threshold
PRIORITY_MATCH_THRESHOLD = 60.0

# Deduplication TTL in days
SEEN_JOBS_TTL_DAYS = 45

# ---------------------------------------------------------------------------
# 1. Target Job Roles & Variations (13 Canonical Roles)
# ---------------------------------------------------------------------------
TARGET_ROLES: List[str] = [
    "AI Engineer",
    "GenAI Engineer",
    "Generative AI Developer",
    "LLM Engineer",
    "Python Backend Developer",
    "Machine Learning Engineer",
    "FastAPI Developer",
    "Python AI Developer",
    "Django Developer",
    "Computer Vision Engineer",
    "Multimodal AI Engineer",
    "Applied AI Engineer",
    "NLP Engineer",
]

# Maps canonical role -> lowercase title phrases / variations used for matching
ROLE_VARIATIONS: Dict[str, List[str]] = {
    "AI Engineer": [
        "ai engineer",
        "artificial intelligence engineer",
        "ai software engineer",
        "associate ai engineer",
        "junior ai engineer",
        "ai developer",
        "ai platform engineer",
        "agentic ai engineer",
        "ai agents engineer",
    ],
    "GenAI Engineer": [
        "genai engineer",
        "gen ai engineer",
        "generative ai engineer",
        "gen-ai engineer",
        "associate genai engineer",
        "junior genai engineer",
    ],
    "Generative AI Developer": [
        "generative ai developer",
        "genai developer",
        "gen ai developer",
        "gen-ai developer",
        "generative ai software engineer",
        "generative ai specialist",
    ],
    "LLM Engineer": [
        "llm engineer",
        "large language model engineer",
        "llm developer",
        "ai/llm engineer",
        "llm application engineer",
        "foundation model engineer",
    ],
    "Python Backend Developer": [
        "python backend developer",
        "python backend engineer",
        "python developer",
        "python software engineer",
        "python engineer",
        "backend developer - python",
        "backend developer (python)",
        "backend engineer - python",
        "backend engineer (python)",
        "junior python developer",
        "associate python developer",
        "software engineer - python",
        "software developer - python",
        "sde 1 - python",
        "sde i - python",
    ],
    "Machine Learning Engineer": [
        "machine learning engineer",
        "ml engineer",
        "ai/ml engineer",
        "ai / ml engineer",
        "aiml engineer",
        "ai & ml engineer",
        "junior machine learning engineer",
        "associate machine learning engineer",
        "ml developer",
        "machine learning developer",
        "deep learning engineer",
    ],
    "FastAPI Developer": [
        "fastapi developer",
        "fastapi engineer",
        "python fastapi developer",
        "backend engineer fastapi",
    ],
    "Python AI Developer": [
        "python ai developer",
        "ai python developer",
        "python ml developer",
        "python ai/ml developer",
        "python ai engineer",
    ],
    "Django Developer": [
        "django developer",
        "python django developer",
        "django backend developer",
        "django engineer",
        "python/django developer",
    ],
    "Computer Vision Engineer": [
        "computer vision engineer",
        "cv engineer",
        "computer vision developer",
        "image processing engineer",
        "vision ai engineer",
        "deep learning computer vision",
    ],
    "Multimodal AI Engineer": [
        "multimodal ai engineer",
        "multimodal ml engineer",
        "vlm engineer",
        "vision language engineer",
        "multimodal engineer",
    ],
    "Applied AI Engineer": [
        "applied ai engineer",
        "applied ml engineer",
        "applied machine learning engineer",
        "applied generative ai engineer",
        "applied scientist i",
        "applied ai developer",
    ],
    "NLP Engineer": [
        "nlp engineer",
        "natural language processing engineer",
        "nlp developer",
        "conversational ai engineer",
        "speech & nlp engineer",
    ],
}

# Compact search queries used on job portals to maximize coverage without redundant rate-limiting
PORTAL_SEARCH_ROLES: List[str] = [
    "AI Engineer",
    "GenAI Engineer",
    "Generative AI Developer",
    "LLM Engineer",
    "Python Backend Developer",
    "Machine Learning Engineer",
    "FastAPI Developer",
    "Python AI Developer",
    "Django Developer",
    "Computer Vision Engineer",
    "Multimodal AI Engineer",
    "Applied AI Engineer",
    "NLP Engineer",
]

# Titles that indicate >3 years seniority or non-matching tracks
EXCLUDED_TITLE_KEYWORDS: List[str] = [
    "staff ",
    "staff,",
    "principal ",
    "director",
    "vp ",
    "vice president",
    "head of ",
    "engineering manager",
    "delivery manager",
    "project manager",
    "product manager",
    "scrum master",
    "architect",
    "distinguished",
    "fellow",
    "sde iii",
    "sde 3",
    "sde-3",
    "sde-iii",
    "swe iii",
    "engineer iii",
    "level 3",
    "l4",
    "l5",
    "l6",
    "lead ",
    "tech lead",
    "team lead",
    "qa ",
    "quality assurance",
    "sdet",
    "manual test",
    "sales ",
    "recruiter",
    "human resources",
    "account executive",
    "ios developer",
    "android developer",
    "flutter developer",
    "salesforce developer",
    "sap ",
    "mainframe",
    "cobol",
    "php developer",
    "ruby on rails",
    ".net developer",
    "c# developer",
    "golang developer",
    "video creator",
    "content creator",
    "graphic designer",
    "prompt writer",
    "iot developer",
    "etl developer",
]

# ---------------------------------------------------------------------------
# 2. Strict Location & Remote Configuration
# ---------------------------------------------------------------------------
# Allowed cities for On-site (WFO) and Hybrid jobs ONLY:
ALLOWED_ONSITE_CITIES: Dict[str, List[str]] = {
    "Hyderabad": [
        "hyderabad",
        "secunderabad",
        "cyberabad",
        "gachibowli",
        "hitec city",
        "hitech city",
        "madhapur",
        "kondapur",
        "telangana",
    ],
    "Bangalore": [
        "bangalore",
        "bengaluru",
        "whitefield",
        "koramangala",
        "indiranagar",
        "hsr layout",
        "electronic city",
        "bellandur",
        "marathahalli",
        "karnataka",
    ],
    "Pune": [
        "pune",
        "hinjewadi",
        "kharadi",
        "magarpatta",
        "baner",
        "wakad",
        "viman nagar",
        "hadapsar",
    ],
    "Chennai": [
        "chennai",
        "omr",
        "guindy",
        "taramani",
        "sholinganallur",
        "perungudi",
        "ambattur",
        "tamil nadu",
    ],
}

# Indian cities/states used to detect "India-valid" listings when work_mode is Remote
INDIA_INDICATORS: List[str] = [
    "india",
    "pan india",
    "pan-india",
    "anywhere in india",
    "remote - india",
    "remote (india)",
    "india remote",
    "hyderabad",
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
    "greater noida",
    "kolkata",
    "ahmedabad",
    "kochi",
    "coimbatore",
    "jaipur",
    "indore",
    "chandigarh",
    "thiruvananthapuram",
    "trivandrum",
    "visakhapatnam",
    "bhubaneswar",
    "nagpur",
    "surat",
    "vadodara",
    "remote",
    "work from home",
    "wfh",
    "worldwide",
    "global",
    "anywhere",
    "apac",
]

# Explicit non-India geo restrictions that disqualify a "Remote" listing
FOREIGN_ONLY_INDICATORS: List[str] = [
    "us only",
    "u.s. only",
    "usa only",
    "united states only",
    "must reside in the us",
    "must be located in the us",
    "based in the us",
    "us citizens only",
    "u.s. citizens",
    "uk only",
    "united kingdom only",
    "eu only",
    "europe only",
    "emea only",
    "latam only",
    "latin america only",
    "canada only",
    "north america only",
    "australia only",
    "anz only",
    "japan only",
    "korea only",
    "brazil only",
    "mexico only",
    "poland only",
    "germany only",
    "spain only",
    "remote - us",
    "remote (us)",
    "remote, us",
    "remote - uk",
    "remote (uk)",
    "remote - canada",
    "remote - europe",
    "remote - latam",
    "remote - emea",
]

# Non-allowed Indian/foreign cities for WFO/Hybrid rejection
DISALLOWED_ONSITE_CITIES: List[str] = [
    "mumbai",
    "navi mumbai",
    "thane",
    "gurgaon",
    "gurugram",
    "noida",
    "greater noida",
    "new delhi",
    "delhi",
    "faridabad",
    "ghaziabad",
    "kolkata",
    "ahmedabad",
    "gandhinagar",
    "kochi",
    "trivandrum",
    "thiruvananthapuram",
    "coimbatore",
    "jaipur",
    "indore",
    "mohali",
    "chandigarh",
    "san francisco",
    "new york",
    "seattle",
    "austin",
    "boston",
    "chicago",
    "london",
    "berlin",
    "amsterdam",
    "toronto",
    "vancouver",
    "singapore",
    "dubai",
    "tokyo",
    "sydney",
]

# ---------------------------------------------------------------------------
# 3. Confirmed Resume Skills vs Related Skills Taxonomy
# ---------------------------------------------------------------------------
# Map of Canonical Confirmed Skill -> regex/keyword patterns (case-insensitive)
CONFIRMED_RESUME_SKILLS: Dict[str, List[str]] = {
    "Python": [r"\bpython\b", r"\bpython3\b"],
    "FastAPI": [r"\bfastapi\b", r"\bfast api\b"],
    "Django": [r"\bdjango\b", r"\bdjango rest framework\b", r"\bdrf\b"],
    "Flask": [r"\bflask\b"],
    "REST APIs": [r"\brest api\b", r"\brestful\b", r"\brest apis\b", r"\bapi development\b"],
    "MongoDB": [r"\bmongodb\b", r"\bmongo\b", r"\bnosql\b"],
    "MySQL": [r"\bmysql\b"],
    "SQL": [r"\bsql\b", r"\bpostgresql\b", r"\brelational database\b"],
    "LLMs": [r"\bllm\b", r"\bllms\b", r"\blarge language model\b", r"\blarge language models\b"],
    "VLMs": [r"\bvlm\b", r"\bvlms\b", r"\bvision[- ]language\b", r"\bmultimodal\b"],
    "Generative AI": [r"\bgenerative ai\b", r"\bgenai\b", r"\bgen ai\b", r"\bgen-ai\b"],
    "Transformers": [r"\btransformers\b", r"\btransformer models\b", r"\bbert\b", r"\bgpt\b"],
    "PyTorch": [r"\bpytorch\b", r"\btorch\b"],
    "Diffusion Models": [r"\bdiffusion\b", r"\bstable diffusion\b", r"\bflux\b", r"\bcontrolnet\b", r"\bcomfyui\b"],
    "Google Gemini": [r"\bgemini\b", r"\bgoogle ai\b", r"\bvertex ai\b"],
    "Groq": [r"\bgroq\b"],
    "Hugging Face": [r"\bhugging\s*face\b", r"\bpeft\b", r"\blora\b", r"\bdiffusers\b"],
    "OpenCV": [r"\bopencv\b", r"\bcv2\b"],
    "NumPy": [r"\bnumpy\b"],
    "Pandas": [r"\bpandas\b"],
    "Pillow": [r"\bpillow\b", r"\bpil\b"],
    "RabbitMQ": [r"\brabbitmq\b", r"\bamqp\b", r"\bmessage queue\b", r"\bmessage broker\b"],
    "Docker": [r"\bdocker\b", r"\bcontainerization\b", r"\bcontainers\b"],
    "Linux": [r"\blinux\b", r"\bunix\b", r"\bbash\b", r"\bshell scripting\b"],
    "Ubuntu": [r"\bubuntu\b"],
    "Amazon S3": [r"\bamazon s3\b", r"\baws s3\b", r"\bs3 bucket\b", r"\bs3\b"],
    "Git and GitHub": [r"\bgit\b", r"\bgithub\b", r"\bversion control\b"],
    "Playwright": [r"\bplaywright\b", r"\bbrowser automation\b"],
    "Computer Vision": [r"\bcomputer vision\b", r"\bobject detection\b", r"\byolo\b", r"\bsegmentation\b", r"\bocr\b"],
    "Image and Video Processing": [r"\bimage processing\b", r"\bvideo processing\b", r"\bffmpeg\b"],
    "GPU Optimization": [r"\bgpu\b", r"\bcuda\b", r"\btensorrt\b", r"\bvllm\b", r"\bquantization\b", r"\bonnx\b"],
    "AI Model Integration": [r"\bmodel integration\b", r"\bai integration\b", r"\bmodel serving\b", r"\binference\b"],
    "Asynchronous Processing": [r"\basyncio\b", r"\basynchronous\b", r"\basync\b", r"\baiohttp\b", r"\bhttpx\b"],
    "AI Orchestration": [r"\bai orchestration\b", r"\bagentic\b", r"\bai agents\b", r"\bmulti-agent\b", r"\borchestration\b"],
    "Prompt Engineering": [r"\bprompt engineering\b", r"\bprompt design\b", r"\bfew-shot\b"],
}

# Related ecosystem technologies mentioned in job descriptions — NOT assumed on resume
# unless explicitly confirmed inside a parsed resume file!
RELATED_ECOSYSTEM_SKILLS: Dict[str, List[str]] = {
    "RAG": [r"\brag\b", r"\bretrieval[- ]augmented generation\b"],
    "LangChain": [r"\blangchain\b", r"\blanggraph\b"],
    "LlamaIndex": [r"\bllamaindex\b", r"\bllama[- ]index\b"],
    "Vector Databases": [
        r"\bvector database\b",
        r"\bvector db\b",
        r"\bpinecone\b",
        r"\bweaviate\b",
        r"\bqdrant\b",
        r"\bchromadb\b",
        r"\bmilvus\b",
        r"\bfaiss\b",
        r"\bpgvector\b",
    ],
    "Embeddings": [r"\bembeddings\b", r"\bvector search\b", r"\bsemantic search\b"],
    "Redis": [r"\bredis\b"],
    "Celery": [r"\bcelery\b"],
    "AWS": [r"\baws\b", r"\bamazon web services\b", r"\bec2\b", r"\blambda\b", r"\bsagemaker\b", r"\bbedrock\b"],
    "Azure": [r"\bazure\b", r"\bazure openai\b"],
    "GCP": [r"\bgcp\b", r"\bgoogle cloud\b"],
    "Kubernetes": [r"\bkubernetes\b", r"\bk8s\b"],
    "TensorFlow": [r"\btensorflow\b", r"\bkeras\b"],
    "Scikit-Learn": [r"\bscikit-learn\b", r"\bsklearn\b"],
    "Kafka": [r"\bkafka\b"],
    "GraphQL": [r"\bgraphql\b"],
    "PostgreSQL": [r"\bpostgresql\b", r"\bpostgres\b"],
    "React": [r"\breact\b", r"\breactjs\b", r"\bnext\.js\b"],
    "TypeScript": [r"\btypescript\b"],
    "CI/CD": [r"\bci/cd\b", r"\bgithub actions\b", r"\bjenkins\b"],
}

# Core high-weight skills for AI/Python developer matching
HIGH_WEIGHT_SKILLS = {
    "Python",
    "FastAPI",
    "Django",
    "Flask",
    "LLMs",
    "VLMs",
    "Generative AI",
    "PyTorch",
    "Transformers",
    "Computer Vision",
    "Diffusion Models",
    "OpenCV",
    "Hugging Face",
    "Google Gemini",
    "REST APIs",
    "AI Orchestration",
    "Prompt Engineering",
}

# ---------------------------------------------------------------------------
# 4. Official Company Career Pages Registry (Direct ATS Public Boards)
# ---------------------------------------------------------------------------
# Verified public ATS board slugs for AI/ML, GenAI, SaaS, Product & Tech companies
# that hire in Bangalore, Hyderabad, Pune, Chennai, and Remote-India.
GREENHOUSE_COMPANIES: List[Tuple[str, str]] = [
    ("Razorpay", "razorpaysoftwareprivatelimited"),
    ("Postman", "postman"),
    ("BrowserStack", "browserstack"),
    ("Chargebee", "chargebee"),
    ("Druva", "druva"),
    ("CleverTap", "clevertap"),
    ("PubMatic", "pubmatic"),
    ("Yugabyte", "yugabyte"),
    ("Databricks", "databricks"),
    ("Stripe", "stripe"),
    ("Cloudflare", "cloudflare"),
    ("Rubrik", "rubrik"),
    ("Harness", "harnessinc"),
    ("Twilio", "twilio"),
    ("Okta", "okta"),
    ("GitLab", "gitlab"),
    ("Canonical", "canonical"),
    ("Scale AI", "scaleai"),
    ("Weights & Biases", "wandb"),
    ("Anthropic", "anthropic"),
    ("Together AI", "togetherai"),
    ("Fireworks AI", "fireworksai"),
    ("Glean", "gleanwork"),
    ("Moveworks", "moveworks"),
    ("Harvey", "harvey"),
    ("Vercel", "vercel"),
    ("Supabase", "supabase"),
    ("Grafana Labs", "grafanalabs"),
    ("Elastic", "elastic"),
    ("MongoDB", "mongodb"),
    ("Cockroach Labs", "cockroachlabs"),
    ("Confluent", "confluent"),
    ("Affirm", "affirm"),
    ("Reddit", "reddit"),
    ("Pinterest", "pinterest"),
    ("Dropbox", "dropbox"),
    ("Remote.com", "remotecom"),
    ("Deel", "deel"),
    ("Turing", "turing"),
    ("EPAM", "epam"),
    ("InMobi", "inmobi"),
    ("udemy", "udemy"),
    ("Coursera", "coursera"),
    ("Duolingo", "duolingo"),
    ("Figma", "figma"),
    ("Notion", "notion"),
    ("Airtable", "airtable"),
    ("Brex", "brex"),
]

LEVER_COMPANIES: List[Tuple[str, str]] = [
    ("CRED", "cred"),
    ("Meesho", "meesho"),
    ("Zeta", "zeta"),
    ("Juspay", "juspay"),
    ("Hasura", "hasura"),
    ("Yellow.ai", "yellowai"),
    ("Kore.ai", "kore"),
    ("Uniphore", "uniphore"),
    ("Observe.AI", "observeai"),
    ("Innovaccer", "innovaccer"),
    ("Whatfix", "whatfix"),
    ("Mindtickle", "mindtickle"),
    ("Sprinklr", "sprinklr"),
    ("Hugging Face", "huggingface"),
    ("Cohere", "cohere"),
    ("Mistral AI", "mistral"),
    ("Perplexity", "perplexityai"),
    ("Anyscale", "anyscale"),
    ("Modal", "modal"),
    ("Baseten", "baseten"),
    ("Weaviate", "weaviate"),
    ("Pinecone", "pinecone"),
    ("Palantir", "palantir"),
    ("Spotify", "spotify"),
    ("Netflix", "netflix"),
    ("Zoox", "zoox"),
    ("Nuro", "nuro"),
    ("Toptal", "toptal"),
    ("Kraken", "kraken"),
]

ASHBY_COMPANIES: List[Tuple[str, str]] = [
    ("Composio", "composio"),
    ("Portkey", "portkey"),
    ("Sarvam AI", "sarvam"),
    ("Qdrant", "qdrant"),
    ("LangChain", "langchain"),
    ("LlamaIndex", "llamaindex"),
    ("ElevenLabs", "elevenlabs"),
    ("Runway", "runway"),
    ("Pika", "pika"),
    ("Cursor", "anysphere"),
    ("Linear", "linear"),
    ("Retool", "retool"),
    ("PostHog", "posthog"),
    ("Render", "render"),
    ("Railway", "railway"),
    ("Replit", "replit"),
    ("Cohere", "cohere"),
    ("Deepgram", "deepgram"),
    ("Cartesia", "cartesia"),
    ("LiveKit", "livekit"),
    ("Braintrust", "braintrust"),
    ("Patronus AI", "patronus-ai"),
    ("Vellum", "vellum"),
    ("Dust", "dust"),
    ("n8n", "n8n"),
    ("Plane", "plane"),
    ("Appsmith", "appsmith"),
]

SMARTRECRUITERS_COMPANIES: List[Tuple[str, str]] = [
    ("Freshworks", "Freshworks"),
    ("Nagarro", "Nagarro"),
    ("Visa", "Visa"),
    ("Bosch", "BoschGroup"),
    ("ServiceNow", "ServiceNow"),
    ("Palo Alto Networks", "PaloAltoNetworks2"),
    ("Publicis Sapient", "PublicisSapient"),
    ("NielsenIQ", "NielsenIQ"),
    ("Western Digital", "WesternDigital"),
    ("Microchip", "MicrochipTechnologyInc"),
]

# Workday CXS Public Career Endpoints: (Company, host, tenant, site)
WORKDAY_COMPANIES: List[Tuple[str, str, str, str]] = [
    ("NVIDIA", "nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite"),
    ("Salesforce", "salesforce.wd12.myworkdayjobs.com", "salesforce", "External_Career_Site"),
    ("Adobe", "adobe.wd5.myworkdayjobs.com", "adobe", "external_experienced"),
    ("Qualcomm", "qualcomm.wd5.myworkdayjobs.com", "qualcomm", "External"),
    ("Mastercard", "mastercard.wd1.myworkdayjobs.com", "mastercard", "CorporateCareers"),
    ("Dell", "dell.wd1.myworkdayjobs.com", "dell", "External"),
    ("Intel", "intel.wd1.myworkdayjobs.com", "intel", "External"),
    ("Cisco", "cisco.wd5.myworkdayjobs.com", "cisco", "Cisco_Careers"),
    ("ServiceNow", "servicenow.wd1.myworkdayjobs.com", "servicenow", "Careers"),
    ("PayPal", "paypal.wd1.myworkdayjobs.com", "paypal", "jobs"),
    ("Workday", "workday.wd5.myworkdayjobs.com", "workday", "Workday"),
    ("Autodesk", "autodesk.wd1.myworkdayjobs.com", "autodesk", "Ext"),
    ("AstraZeneca", "astrazeneca.wd3.myworkdayjobs.com", "astrazeneca", "Careers"),
    ("NatWest Group", "natwest.wd3.myworkdayjobs.com", "natwest", "RBS"),
    ("S&P Global", "spgi.wd5.myworkdayjobs.com", "spgi", "SPGI_Careers"),
    ("Fidelity", "fmr.wd1.myworkdayjobs.com", "fmr", "FidelityCareers"),
]

# HTTP settings
MODERN_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": MODERN_USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9",
}
