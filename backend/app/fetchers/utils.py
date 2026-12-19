import asyncio
import html
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.schemas.job import WorkplaceType

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

INDIA_CITY_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru",
    "bengaluru": "Bengaluru",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "poona": "Pune",
    "chennai": "Chennai",
    "madras": "Chennai",
    "gurgaon": "Gurugram",
    "gurugram": "Gurugram",
    "noida": "Noida",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "new delhi": "New Delhi",
    "delhi": "Delhi",
    "kolkata": "Kolkata",
    "calcutta": "Kolkata",
    "ahmedabad": "Ahmedabad",
    "kochi": "Kochi",
    "thiruvananthapuram": "Thiruvananthapuram",
    "trivandrum": "Thiruvananthapuram",
    "chandigarh": "Chandigarh",
    "jaipur": "Jaipur",
    "indore": "Indore",
    "coimbatore": "Coimbatore",
    "mysore": "Mysuru",
    "mysuru": "Mysuru",
    "bhubaneswar": "Bhubaneswar",
    "nagpur": "Nagpur",
}

INDIA_INDICATORS = (
    "india",
    ", in",
    " ind",
    *INDIA_CITY_ALIASES.keys(),
)

# Ordered pairs: (canonical display name, regex pattern)
SKILL_PATTERNS: list[tuple[str, str]] = [
    ("Python", r"\bpython\b"),
    ("Java", r"\bjava\b"),
    ("Go", r"(?:\b[Gg]olang\b|\bGo\b(?!\s+(?:to|beyond|further|far|live|through|into|up|down|with|on|for)))"),
    ("Rust", r"\brust\b"),
    ("C++", r"(?:^|[\s,;/(\[])c\+\+(?:$|[\s,;/)!.\]])"),
    ("C#", r"(?:^|[\s,;/(\[])c#(?:$|[\s,;/)!.\]])"),
    (".NET", r"(?:^|[\s,;/(\[])\.net\b"),
    ("TypeScript", r"\btypescript\b"),
    ("JavaScript", r"\bjavascript\b"),
    ("React", r"\breact(?:\.js|js)?\b"),
    ("Next.js", r"\bnext\.?js\b"),
    ("Node.js", r"\bnode\.?js\b"),
    ("Angular", r"\bangular\b"),
    ("FastAPI", r"\bfastapi\b"),
    ("Django", r"\bdjango\b"),
    ("Spring Boot", r"\bspring\s*boot\b"),
    ("SQL", r"\bsql\b"),
    ("PostgreSQL", r"\bpostgres(?:ql)?\b"),
    ("MySQL", r"\bmysql\b"),
    ("Oracle DB", r"\boracle\s*(?:db|database|pl/sql|rac)\b"),
    ("PL/SQL", r"\bpl/sql\b"),
    ("NoSQL", r"\bnosql\b"),
    ("MongoDB", r"\bmongodb\b"),
    ("Redis", r"\bredis\b"),
    ("Kafka", r"\bkafka\b"),
    ("Spark", r"\b(?:apache\s+)?spark\b"),
    ("Snowflake", r"\bsnowflake\b"),
    ("Databricks", r"\bdatabricks\b"),
    ("AWS", r"\b(?:aws|amazon web services)\b"),
    ("GCP", r"\b(?:gcp|google cloud(?: platform)?)\b"),
    ("Azure", r"\bazure\b"),
    ("OCI", r"\b(?:oci|oracle cloud infrastructure)\b"),
    ("Kubernetes", r"\b(?:kubernetes|k8s)\b"),
    ("Docker", r"\bdocker\b"),
    ("Terraform", r"\bterraform\b"),
    ("Linux", r"\blinux\b"),
    ("CI/CD", r"\bci/cd\b"),
    ("Git", r"\bgit\b"),
    ("Microservices", r"\bmicroservices\b"),
    ("Distributed Systems", r"\bdistributed\s+systems\b"),
    ("REST API", r"\brest(?:ful)?\s*apis?\b"),
    ("GraphQL", r"\bgraphql\b"),
    ("Machine Learning", r"\bmachine\s+learning\b"),
    ("Deep Learning", r"\bdeep\s+learning\b"),
    ("GenAI / LLM", r"\b(?:generative\s+ai|genai|llms?|large\s+language\s+models?)\b"),
    ("AI", r"\b(?:ai|artificial\s+intelligence)\b"),
    ("PyTorch", r"\bpytorch\b"),
    ("TensorFlow", r"\btensorflow\b"),
    ("NLP", r"\bnlp\b"),
    ("Data Engineering", r"\bdata\s+engineering\b"),
    ("Data Science", r"\bdata\s+scien(?:ce|tist)\b"),
    ("Analytics", r"\banalytics\b"),
    ("Salesforce", r"\bsalesforce\b"),
    ("Apex", r"\bapex\b"),
    ("LWC", r"\b(?:lwc|lightning web components?)\b"),
    ("MuleSoft", r"\bmulesoft\b"),
    ("Tableau", r"\btableau\b"),
    ("Power BI", r"\bpower\s*bi\b"),
    ("Cybersecurity", r"\b(?:cyber\s*security|infosec|iam|siem|zero\s+trust)\b"),
    ("Networking", r"\b(?:networking|bgp|dns|tcp/ip|load\s+balanc)\b"),
    ("DevOps / SRE", r"\b(?:devops|sre|site\s+reliability)\b"),
    ("QA / Automation", r"\b(?:selenium|playwright|cypress|qa\s+automation|test\s+automation)\b"),
    ("Product Management", r"\bproduct\s+manage(?:r|ment)\b"),
    ("Program Management", r"\bprogram\s+manage(?:r|ment)\b"),
    ("Finance / FP&A", r"\b(?:fp&a|financial\s+(?:planning|analysis|modeling)|accounting|chartered\s+accountant)\b"),
    ("Enterprise Sales", r"\b(?:account\s+executive|enterprise\s+sales|gtm|go-to-market|b2b\s+sales)\b"),
    ("Supply Chain", r"\b(?:supply\s+chain|logistics|transportation|fleet|freight|warehouse)\b"),
    ("ERP / Fusion", r"\b(?:erp|fusion\s+cloud|netsuite|hcm)\b"),
    ("Software Engineering", r"\bsoftware\s+(?:engineer(?:ing)?|dev(?:eloper)?|development)\b"),
    ("Cloud Architecture", r"\bcloud\s+(?:solution\s+)?architect(?:ure)?\b"),
    ("Technical Support", r"\btechnical\s+support\b"),
    ("Hardware / Silicon", r"\b(?:silicon|asic|rtl|verilog|systemverilog|vlsi|design\s+verification)\b"),
]

_COMPILED_SKILLS: list[tuple[str, re.Pattern[str]]] = [
    (
        label,
        re.compile(pattern) if label == "Go" else re.compile(pattern, re.IGNORECASE),
    )
    for label, pattern in SKILL_PATTERNS
]

_EXP_RANGE_RE = re.compile(
    r"(\d{1,2})\s*(?:-|–|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)",
    re.IGNORECASE,
)
_EXP_MIN_RE = re.compile(
    r"(?:minimum\s+(?:of\s+)?|at\s+least\s+)?(\d{1,2})\s*(\+)?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:relevant\s+|work\s+|industry\s+|professional\s+)?experience",
    re.IGNORECASE,
)
_EXP_SIMPLE_RE = re.compile(
    r"(\d{1,2})\+\s*(?:years?|yrs?)",
    re.IGNORECASE,
)


async def request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    max_retries: int = 1,
    backoff_base: float = 0.5,
    **kwargs: Any,
) -> httpx.Response:
    """Execute an HTTP request with exponential backoff on transient failures."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = await client.request(method, url, **kwargs)
            if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                retry_after = response.headers.get("Retry-After")
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else backoff_base * (2**attempt)
                )
                await asyncio.sleep(min(delay, 6.0))
                continue
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as exc:
            last_exc = exc
            if exc.response.status_code not in RETRYABLE_STATUS_CODES or attempt >= max_retries:
                raise
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt >= max_retries:
                raise
            await asyncio.sleep(backoff_base * (2**attempt))

    assert last_exc is not None
    raise last_exc


def strip_html(raw_html: str | None) -> str:
    """Convert raw or HTML-entity-escaped HTML fragments to normalized plain text."""
    if not raw_html:
        return ""
    text = raw_html
    for _ in range(2):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    if "<" in text:
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.find_all(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator=" ", strip=True)
        text = html.unescape(text)
    text = text.replace("\x00", "").replace("\xa0", " ")
    text = re.sub(r"<[a-z/][^>]*$", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def extract_experience_range(*text_parts: str | None) -> str | None:
    """Extract normalized years-of-experience string from job text."""
    combined = " ".join(part for part in text_parts if part)
    if not combined:
        return None

    m_range = _EXP_RANGE_RE.search(combined)
    if m_range:
        low, high = int(m_range.group(1)), int(m_range.group(2))
        if 0 <= low <= high <= 30:
            return f"{low}-{high} yrs"

    m_min = _EXP_MIN_RE.search(combined)
    if m_min:
        years = int(m_min.group(1))
        if 0 < years <= 30:
            return f"{years}+ yrs"

    m_simple = _EXP_SIMPLE_RE.search(combined)
    if m_simple:
        years = int(m_simple.group(1))
        if 0 < years <= 30:
            return f"{years}+ yrs"

    return None


def extract_skills(*text_parts: str | None, max_skills: int = 8) -> list[str]:
    """Extract matched technology and role keywords from title and description."""
    combined = " ".join(part for part in text_parts if part)
    if not combined:
        return []

    found: list[str] = []
    for label, pattern in _COMPILED_SKILLS:
        if pattern.search(combined):
            found.append(label)
            if len(found) >= max_skills:
                break
    return found


def normalize_workplace_type(raw_value: str | None, *text_hints: str | None) -> WorkplaceType:
    """Normalize portal-specific workplace flags and text hints to unified enum."""
    raw = (raw_value or "").strip().lower()
    if raw:
        if any(tok in raw for tok in ("remote", "virtual", "work from home", "wfh")):
            return "Remote"
        if any(tok in raw for tok in ("hybrid", "flexible", "flex")):
            return "Hybrid"
        if any(tok in raw for tok in ("onsite", "on-site", "on site", "in person", "in-office", "office")):
            return "On-site"

    combined = " ".join(part for part in text_hints if part).lower()
    if any(tok in combined for tok in ("100% remote", "fully remote", "remote - india", "remote, india")):
        return "Remote"
    if "hybrid" in combined:
        return "Hybrid"
    if any(tok in combined for tok in ("in-office", "on-site", "onsite")):
        return "On-site"
    return "Not Specified"


def is_india_location(location: str) -> bool:
    """Delegate India location filtering to shared location_filter module."""
    from app.fetchers.location_filter import is_india_or_india_remote

    return is_india_or_india_remote(location)


def _format_single_location(raw: str) -> str:
    cleaned = re.sub(r"\s+", " ", raw).strip(" ,;-")
    if not cleaned:
        return ""

    # Handle "India, Telangana, Hyderabad" -> "Hyderabad, India"
    if cleaned.lower().startswith("india,"):
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if len(parts) >= 3:
            city = parts[-1]
            canonical = INDIA_CITY_ALIASES.get(city.lower(), city)
            return f"{canonical}, India"
        if len(parts) == 2:
            place = parts[1]
            canonical = INDIA_CITY_ALIASES.get(place.lower(), place)
            return f"{canonical}, India"

    # Handle "India - Bangalore" -> "Bengaluru, India"
    if cleaned.lower().startswith("india -"):
        place = cleaned.split("-", 1)[1].strip()
        if place.lower() == "remote":
            return "Remote, India"
        canonical = INDIA_CITY_ALIASES.get(place.lower(), place)
        return f"{canonical}, India"

    # Handle "BENGALURU, KARNATAKA, India" or "Gurugram, Haryana, India"
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if parts:
        first_low = parts[0].lower()
        if first_low in INDIA_CITY_ALIASES:
            parts[0] = INDIA_CITY_ALIASES[first_low]
        elif first_low == "virtual":
            if len(parts) > 1:
                return f"Virtual ({parts[1]}), India"
            return "Remote, India"
        if parts[-1].upper() in ("IND", "IN", "INDIA"):
            parts[-1] = "India"
        for idx in range(1, len(parts) - 1):
            if parts[idx].isupper() and len(parts[idx]) > 2:
                parts[idx] = parts[idx].title()
        return ", ".join(parts)

    return cleaned


def normalize_india_locations(raw_locations: list[str], *, filter_to_india: bool = True) -> list[str]:
    """Deduplicate, standardize, and optionally filter location strings to India."""
    seen: set[str] = set()
    result: list[str] = []

    for loc in raw_locations:
        if not loc or not loc.strip():
            continue
        if filter_to_india and not is_india_location(loc):
            continue
        formatted = _format_single_location(loc)
        if formatted and formatted.lower() not in seen:
            seen.add(formatted.lower())
            result.append(formatted)

    if not result and raw_locations and not filter_to_india:
        # Only preserve raw non-India strings when filtering is explicitly disabled
        for loc in raw_locations:
            formatted = _format_single_location(loc)
            if formatted and formatted.lower() not in seen:
                seen.add(formatted.lower())
                result.append(formatted)

    return result


def parse_date_to_iso(raw_value: str | int | float | None) -> str | None:
    """Parse epoch seconds, ISO dates, or relative Workday/portal date strings to YYYY-MM-DD."""
    if raw_value is None:
        return None

    if isinstance(raw_value, (int, float)):
        ts = float(raw_value)
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return None

    text = str(raw_value).strip()
    if not text:
        return None

    m_ms_date = re.search(r"/Date\((\d{10,13})(?:[+-]\d{4})?\)/", text)
    if m_ms_date:
        ts = float(m_ms_date.group(1))
        if ts > 1e12:
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (OSError, OverflowError, ValueError):
            return None

    low = text.lower()
    today = datetime.now(timezone.utc).date()
    if "today" in low:
        return today.isoformat()
    if "yesterday" in low:
        return (today - timedelta(days=1)).isoformat()
    m_days = re.search(r"(\d+)\+?\s*days?\s+ago", low)
    if m_days:
        return (today - timedelta(days=int(m_days.group(1)))).isoformat()

    # Exact ISO date prefix e.g. 2026-12-14T...
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m_iso:
        return m_iso.group(1)

    for fmt in ("%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    return text


_ROLE_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "QA / SDET",
        re.compile(
            r"\b(?:sdet|qa\b|quality\s+assurance|test\s+engineer|automation\s+test|quality\s+engineer)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Security",
        re.compile(
            r"\b(?:security|cybersecurity|infosec|appsec|devsecops|iam\b|soc\s+analyst|threat|penetration)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "AI / ML",
        re.compile(
            r"\b(?:ai\b|ml\b|ai/ml|machine\s+learning|deep\s+learning|genai|generative\s+ai|llm|nlp|computer\s+vision|applied\s+scient(?:ist|ific)?|data\s+scien(?:ce|tist)|research\s+scient(?:ist|ific)?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Mobile",
        re.compile(
            r"\b(?:android|ios\b|swift|kotlin|flutter|react\s+native|mobile\s+(?:engineer|developer|app))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Full Stack",
        re.compile(r"\b(?:full[\s-]?stack)\b", re.IGNORECASE),
    ),
    (
        "Frontend",
        re.compile(
            r"\b(?:front[\s-]?end|ui\s+engineer|ux\s+engineer|react\b|angular\b|vue\.?js)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "DevOps & Cloud",
        re.compile(
            r"\b(?:devops|sre|site\s+reliability|cloud\s+(?:engineer|architect|solution|infra)|kubernetes|infrastructure\s+engineer|platform\s+engineer|network\s+(?:engineer|development)|sysops|data\s+center)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Data Engineering & Analytics",
        re.compile(
            r"\b(?:data\s+engineer|analytics|bi\s+engineer|business\s+intelligence|data\s+analyst|etl|snowflake|databricks|big\s+data)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Product & Design",
        re.compile(
            r"\b(?:product\s+manage(?:r|ment)|product\s+design(?:er)?|ui/ux|ux\s+design(?:er)?|ux\s+research(?:er)?|technical\s+program\s+manage(?:r|ment)|program\s+manage(?:r|ment))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Backend",
        re.compile(
            r"\b(?:back[\s-]?end|software\s+(?:engineer(?:ing)?|developer|dev\b|development)|programmer|sde\b|swe\b|mts\b|systems?\s+engineer|distributed\s+systems|core\s+infrastructure|platform\s+software|technical\s+architect|solutions?\s+architect)\b",
            re.IGNORECASE,
        ),
    ),
]


def classify_normalized_role(title: str, skills: list[str] | None = None) -> str:
    """Classify a job posting into one of the canonical Phase 2 role buckets."""
    for bucket, pattern in _ROLE_RULES:
        if pattern.search(title):
            return bucket

    if skills:
        skill_text = " ".join(skills)
        if re.search(r"\b(?:Machine Learning|Deep Learning|GenAI / LLM|PyTorch|TensorFlow|NLP)\b", skill_text):
            return "AI / ML"
        if re.search(r"\b(?:Data Engineering|Data Science|Snowflake|Databricks|Spark|Tableau|Power BI)\b", skill_text):
            return "Data Engineering & Analytics"
        if re.search(r"\b(?:Kubernetes|Docker|Terraform|DevOps / SRE|AWS|GCP|Azure|OCI)\b", skill_text):
            return "DevOps & Cloud"
        if re.search(r"\b(?:Cybersecurity)\b", skill_text):
            return "Security"
        if re.search(r"\b(?:QA / Automation)\b", skill_text):
            return "QA / SDET"
        if re.search(r"\b(?:React|Angular|Next\.js|TypeScript)\b", skill_text):
            return "Frontend"
        if re.search(r"\b(?:Python|Java|Go|C\+\+|C#|Node\.js|FastAPI|Django|Spring Boot|Microservices)\b", skill_text):
            return "Backend"

    return "Other"


def extract_city_names(locations: list[str], workplace_type: str = "Not Specified") -> list[str]:
    """Extract standardized India city names (e.g. Bengaluru, Hyderabad, Gurugram, Remote)."""
    cities: list[str] = []
    seen: set[str] = set()

    for loc in locations:
        if not loc:
            continue
        low = loc.strip().lower()
        if low in ("in-office", "in office", "onsite", "on-site", "hybrid", "full-time", "part-time"):
            continue
        if "virtual" in low or low.startswith("remote"):
            city = "Remote"
        else:
            first_part = re.sub(r"^in[\s-]+", "", loc.split(",")[0].strip(), flags=re.IGNORECASE)
            city = INDIA_CITY_ALIASES.get(first_part.lower(), first_part)
            if city.lower() in ("india", "multiple locations"):
                continue
        if city and city.lower() not in seen:
            seen.add(city.lower())
            cities.append(city)

    if workplace_type == "Remote" and "remote" not in seen:
        cities.append("Remote")
        seen.add("remote")

    if not cities:
        cities.append("India")

    return cities


def parse_experience_bounds(
    experience_range: str | None,
    title: str = "",
) -> tuple[int | None, int | None, str | None]:
    """Parse structured `(min_years, max_years, display_label)` via shared experience_parser."""
    from app.fetchers.experience_parser import extract_experience_range as _central_parse

    parsed = _central_parse(title=title, description=None, raw_metadata=experience_range)
    return parsed.min_experience_years, parsed.max_experience_years, parsed.experience_label
