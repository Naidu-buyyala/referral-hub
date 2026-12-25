"""3-Layer Hybrid ATS Scoring Engine (₹0/month, single source of truth).

Used identically by BOTH `/jobs/:id/tailor-resume` AND `/referrals/checkout` so
candidates never see conflicting scores.

Layer 1 — Cached Structured JD Parsing (`jobs.jd_requirements` JSONB)
Layer 2 — Context & Skill-Proof Scoring (100 pts total)
    - Required Must-Have Skills (40 pts): 1.0x Work Exp bullet, 0.75x Project, 0.4x Skills-only
    - Semantic Role & Responsibility Fit (25 pts): pure-Python TF-IDF cosine (unigrams + bigrams)
    - Experience & Recency Fit (15 pts)
    - Impact & Measurable Outcomes (10 pts)
    - ATS Readability & Completeness (10 pts)
Layer 3 — Honest Dealbreaker Caps
    - Non-Tech vs Tech Role Mismatch -> cap at 45%
    - Enterprise ERP (SAP/Salesforce/ServiceNow/Workday) Mismatch -> cap at 48%
    - Cross-Track Engineering Mismatch (Backend vs Data/DevOps/Mobile/Security) -> cap at 52%
    - Cross-Track Engineering Mismatch (Backend vs Frontend/QA) -> cap at 56%
    - Primary Title Stack Mismatch (e.g., Java dev vs Go/React/Rust) -> cap at 54%
    - Missing 2+ Mandatory Skills -> cap at 74%
    - Large Experience Deficit (< 50% of min_years) -> cap at 68%
"""
from __future__ import annotations

from collections import Counter, OrderedDict
from functools import lru_cache
import json
import math
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import CandidateProfile, Job
from app.fetchers.utils import extract_skills

# Bump when parsing logic changes so stale cached `jobs.jd_requirements` re-parse cleanly.
_JD_REQ_VERSION = 3

# ---------------------------------------------------------------------------
# Role Families, Primary Stacks & Synonyms
# ---------------------------------------------------------------------------

_ROLE_FAMILY_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("enterprise_erp", (
        "salesforce", "sfdc", "sap", "abap", "servicenow", "workday", "pega",
        "oracle fusion", "oracle ebs", "peoplesoft", "dynamics 365", "mainframe",
        "cobol", "siebel", "mulesoft", "boomi", "sap btp", "s/4hana",
    )),
    ("sales_ops", (
        "sales", "account executive", "business development", "bdr", "sdr",
        "ads ops", "ad ops", "revenue operations", "revops", "sales operations",
        "marketing manager", "growth marketer", "recruiter", "talent acquisition",
        "hr manager", "human resources", "customer success manager", "inside sales",
        "account manager", "partnerships manager",
        "merchandiser", "cashier", "warehouse", "store manager", "retail",
        "brand specialist", "compliance associate", "rights reviewer", "paralegal",
        "attorney", "legal counsel", "pharmacist", "nurse", "physician", "doctor",
        "driver", "delivery associate", "chef", "receptionist", "clerk", "auditor",
        "accountant", "tax analyst", "underwriter", "logistics coordinator",
        "content moderator", "copywriter", "technical writer", "editor",
        "installation technician", "field technician", "maintenance technician",
        "supply chain", "procurement", "buyer", "operations associate",
        "quality service associate", "executive assistant", "office manager",
    )),
    ("product", (
        "product manager", "product owner", "group product manager", "apm",
        "associate product manager", "program manager", "project manager",
    )),
    ("security", (
        "security engineer", "appsec", "application security", "infosec",
        "cybersecurity", "cyber security", "devsecops", "soc analyst",
        "iam engineer", "penetration tester", "cloud security", "secops",
    )),
    ("mobile", (
        "ios developer", "ios engineer", "android developer", "android engineer",
        "mobile engineer", "mobile developer", "flutter developer", "flutter engineer",
        "react native", "swift developer", "kotlin developer",
    )),
    ("qa", (
        "qa engineer", "quality assurance", "sdet", "test engineer", "engineer in test",
        "automation tester", "performance tester", "quality engineer", "qa analyst", "qa lead",
    )),
    ("embedded", (
        "firmware", "embedded", "zigbee", "bluetooth", "rtos", "microcontroller",
        "vlsi", "verilog", "systemverilog", "rtl", "asic", "fpga", "device driver",
        "kernel engineer", "bios", "dsp engineer", "silicon", "physical design",
        "board support", "bsp", "autosar", "can bus",
    )),
    ("support", (
        "support engineer", "client support", "technical support",
        "application support", "production support", "service desk", "help desk",
        "tam", "technical account manager",
    )),
    ("data", (
        "data engineer", "data architect", "aws data", "big data", "etl developer",
        "etl engineer", "data scientist", "machine learning", "ml engineer",
        "ai engineer", "analytics engineer", "business intelligence", "bi analyst",
        "bi developer", "data analyst", "research scientist", "nlp engineer",
        "llm engineer", "lakehouse", "data warehouse", "databricks", "snowflake",
        "pyspark", "mlops",
    )),
    ("devops", (
        "devops", "sre", "site reliability", "platform engineer", "cloud engineer",
        "cloud architect", "solutions architect", "solution architect",
        "aws engineer", "aws architect", "azure engineer", "gcp engineer",
        "infrastructure engineer", "kubernetes engineer", "release engineer",
        "build engineer", "cloud ops", "cloudops", "system administrator",
        "linux engineer", "network engineer",
    )),
    ("frontend", (
        "frontend", "front-end", "front end", "ui engineer", "ui developer",
        "react developer", "react engineer", "angular developer", "angular engineer",
        "vue developer", "vue engineer",
    )),
    ("fullstack", (
        "full stack", "full-stack", "fullstack",
    )),
    ("backend", (
        "backend", "back-end", "back end", "api engineer", "distributed systems",
        "software engineer", "software developer", "sde", "python developer",
        "java developer", "go developer", "golang developer", "node.js developer",
        "systems engineer", "spring boot", "microservices",
    )),
)

# Precompiled word-boundary regexes so "sales" NEVER matches "salesforce"!
_ROLE_FAMILY_REGEXES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (
        fam,
        re.compile(
            r"|".join(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])" for p in patterns),
            re.IGNORECASE,
        ),
    )
    for fam, patterns in _ROLE_FAMILY_PATTERNS
)

# Engineering families that share a core technical track (less severe mismatch than sales_ops)
_TECH_FAMILIES = {"backend", "fullstack", "frontend", "data", "devops", "qa", "mobile", "security", "support", "embedded"}

# Compatible role-family pairs (no cross-track engineering mismatch penalty)
_COMPATIBLE_FAMILY_PAIRS = {
    frozenset({"backend", "fullstack"}),
    frozenset({"frontend", "fullstack"}),
}

_FAMILY_LABELS: dict[str, str] = {
    "backend": "Backend Engineering",
    "fullstack": "Full Stack Engineering",
    "frontend": "Frontend Engineering",
    "mobile": "Mobile Engineering",
    "data": "Data / ML Engineering",
    "devops": "Cloud / DevOps / SRE",
    "qa": "QA / SDET",
    "security": "Security Engineering",
    "support": "Technical Support",
    "embedded": "Embedded / Firmware Engineering",
    "product": "Product / Program Management",
    "sales_ops": "Sales / Business Operations",
    "enterprise_erp": "Enterprise ERP / Platform",
    "other": "General",
}

_SENIOR_LEVEL_TITLE_RE = re.compile(
    r"\b(?:principal|distinguished|fellow|director|vice\s+president|vp|svp|evp|"
    r"head\s+of|chief\s+\w+\s+officer|engineering\s+(?:manager|mgr)|software\s+engineering\s+(?:manager|mgr)|"
    r"senior\s+(?:manager|mgr)|sr\.?\s*(?:manager|mgr)|senior\s+staff|staff\s+(?:[\w-]+\s+){0,2}(?:engineer|sde|developer)|"
    r"technical\s+architect|enterprise\s+architect|chief\s+architect|solutions?\s+architect)\b",
    re.IGNORECASE,
)

# Core target-track proof skills: candidate needs >=2 proven in Exp/Projects to avoid cross-track mismatch
_TRACK_CORE_SKILLS: dict[str, tuple[str, ...]] = {
    "data": (
        "spark", "pyspark", "airflow", "snowflake", "databricks", "dbt", "hadoop",
        "redshift", "bigquery", "etl", "data pipeline", "data warehouse", "lakehouse",
        "pandas", "numpy", "scikit-learn", "pytorch", "tensorflow", "tableau",
        "power bi", "looker", "hive", "flink", "sql", "oracle pl/sql",
    ),
    "devops": (
        "kubernetes", "k8s", "terraform", "ansible", "helm", "ci/cd", "jenkins",
        "github actions", "gitlab ci", "prometheus", "vpc", "cloudformation",
        "ec2", "eks", "ecs", "iam", "argocd", "istio", "linux", "puppet", "chef",
        "aws lambda", "route53", "nginx",
    ),
    "frontend": (
        "react", "angular", "vue", "next.js", "typescript", "css", "html",
        "tailwind", "webpack", "redux", "rxjs", "sass", "vite",
    ),
    "mobile": (
        "android", "ios", "swift", "kotlin", "flutter", "react native", "xcode",
        "jetpack compose", "objective-c", "dart",
    ),
    "qa": (
        "selenium", "cypress", "playwright", "appium", "pytest", "testng", "junit",
        "qa automation", "test automation", "jmeter", "postman", "cucumber",
    ),
    "security": (
        "siem", "soc", "owasp", "penetration testing", "burp", "splunk", "iam",
        "zero trust", "vault", "devsecops", "nessus", "wireshark", "secops",
    ),
    "product": (
        "product management", "product roadmap", "prd", "go-to-market", "gtm",
        "okr", "stakeholder management", "product strategy", "user research",
        "project management", "pmp", "scrum master", "sprint planning",
    ),
    "embedded": (
        "firmware", "embedded", "rtos", "microcontroller", "zigbee", "bluetooth",
        "fpga", "verilog", "systemverilog", "rtl", "vlsi", "asic", "spi", "i2c",
        "uart", "device driver", "kernel", "autosar", "c++", "arm cortex",
    ),
    "enterprise_erp": (
        "salesforce", "apex", "lwc", "sap", "abap", "btp", "s/4hana", "servicenow",
        "workday", "pega", "oracle fusion", "mulesoft", "boomi",
    ),
}

# Explicit primary language/stack tokens detected in a JD TITLE.
# If the title names 1+ stacks and the candidate proves ZERO of them anywhere -> stack mismatch cap!
_PRIMARY_STACK_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Java", r"(?<![a-z0-9])java(?![a-z0-9])|spring\s*boot", ("java", "spring boot", "j2ee", "spring framework")),
    ("Go/Golang", r"(?<![a-z0-9])[Gg]olang(?![a-z0-9])|\bGo\b(?!\s+(?:to|beyond|further|far|live|through|into|up|down|with|on|for|market|getter|Live))", ("golang", "go")),
    ("Rust", r"(?<![a-z0-9])rust(?![a-z0-9])", ("rust",)),
    ("C#/.NET", r"(?<![a-z0-9])(?:\.net|dotnet|c#|csharp|asp\.net)(?![a-z0-9])", (".net", "dotnet", "c#", "csharp", "asp.net")),
    ("C++", r"(?<![a-z0-9])c\+\+(?![a-z0-9])", ("c++", "cpp")),
    ("Ruby/Rails", r"(?<![a-z0-9])(?:ruby|rails|ror)(?![a-z0-9])", ("ruby", "rails", "ruby on rails")),
    ("PHP/Laravel", r"(?<![a-z0-9])(?:php|laravel|symfony)(?![a-z0-9])", ("php", "laravel", "symfony")),
    ("Scala", r"(?<![a-z0-9])scala(?![a-z0-9])", ("scala",)),
    ("Python", r"(?<![a-z0-9])python(?![a-z0-9])", ("python", "django", "fastapi", "flask")),
    ("Node.js", r"(?<![a-z0-9])(?:node\.?js|nodejs)(?![a-z0-9])", ("node.js", "nodejs", "express.js", "nestjs")),
    ("React", r"(?<![a-z0-9])react(?:\.js|js)?(?![a-z0-9])", ("react", "react.js", "reactjs", "next.js")),
    ("Angular", r"(?<![a-z0-9])angular(?![a-z0-9])", ("angular", "angularjs")),
    ("Vue", r"(?<![a-z0-9])vue(?:\.js|js)?(?![a-z0-9])", ("vue", "vue.js", "vuejs", "nuxt")),
    ("iOS/Swift", r"(?<![a-z0-9])(?:ios|swift)(?![a-z0-9])", ("ios", "swift", "objective-c", "xcode")),
    ("Android/Kotlin", r"(?<![a-z0-9])(?:android|kotlin)(?![a-z0-9])", ("android", "kotlin", "jetpack compose")),
    ("Flutter", r"(?<![a-z0-9])flutter(?![a-z0-9])", ("flutter", "dart")),
    ("Salesforce", r"(?<![a-z0-9])(?:salesforce|sfdc|apex|lwc)(?![a-z0-9])", ("salesforce", "sfdc", "apex", "lwc")),
    ("SAP/ABAP", r"(?<![a-z0-9])(?:sap|abap|s/4hana|btp)(?![a-z0-9])", ("sap", "abap", "s/4hana", "btp")),
    ("ServiceNow", r"(?<![a-z0-9])servicenow(?![a-z0-9])", ("servicenow",)),
    ("Workday", r"(?<![a-z0-9])workday(?![a-z0-9])", ("workday",)),
    ("Pega", r"(?<![a-z0-9])pega(?![a-z0-9])", ("pega",)),
    ("Databricks", r"(?<![a-z0-9])databricks(?![a-z0-9])", ("databricks",)),
    ("Snowflake", r"(?<![a-z0-9])snowflake(?![a-z0-9])", ("snowflake",)),
    ("PySpark/Spark", r"(?<![a-z0-9])(?:pyspark|spark)(?![a-z0-9])", ("pyspark", "spark", "apache spark")),
    ("Kubernetes", r"(?<![a-z0-9])(?:kubernetes|k8s|openshift)(?![a-z0-9])", ("kubernetes", "k8s", "openshift")),
    ("Terraform", r"(?<![a-z0-9])terraform(?![a-z0-9])", ("terraform",)),
    ("MuleSoft", r"(?<![a-z0-9])mulesoft(?![a-z0-9])", ("mulesoft",)),
    ("COBOL/Mainframe", r"(?<![a-z0-9])(?:cobol|mainframe|as400)(?![a-z0-9])", ("cobol", "mainframe", "as400")),
)

_PRIMARY_STACK_REGEXES: tuple[tuple[str, re.Pattern[str], tuple[str, ...]], ...] = tuple(
    (label, re.compile(pat) if label == "Go/Golang" else re.compile(pat, re.IGNORECASE), tokens)
    for label, pat, tokens in _PRIMARY_STACK_SPECS
)

# Cloud sub-services: mentioning ONLY 1 narrow service (e.g. "AWS S3") gives 0.35x partial credit,
# NOT 1.0x full proof of broad AWS infrastructure!
_CLOUD_INFRA_SERVICES: dict[str, tuple[str, ...]] = {
    "aws": (
        "ec2", "ecs", "eks", "lambda", "iam", "rds", "vpc", "cloudformation",
        "cloudwatch", "api gateway", "sqs", "sns", "dynamodb", "emr", "glue",
        "redshift", "sagemaker", "route53", "elb", "elasticache", "step functions",
        "kinesis", "s3", "bedrock",
    ),
    "gcp": (
        "gke", "compute engine", "cloud run", "cloud functions", "bigquery",
        "dataflow", "pub/sub", "cloud sql", "vertex ai", "iam", "vpc", "gcs",
    ),
    "azure": (
        "aks", "app service", "azure functions", "cosmos db", "synapse",
        "data factory", "event hub", "key vault", "vnet", "arm template", "bicep",
    ),
}

_BROAD_CLOUD_RE: dict[str, re.Pattern[str]] = {
    "aws": re.compile(r"(?<![a-z0-9])(?:amazon\s+web\s+services|aws(?!\s+(?:s3|sqs|sns|ses|cloudfront)(?![a-z0-9])))(?![a-z0-9])", re.IGNORECASE),
    "gcp": re.compile(r"(?<![a-z0-9])(?:google\s+cloud(?:\s+platform)?|gcp(?!\s+(?:storage|bucket)(?![a-z0-9])))(?![a-z0-9])", re.IGNORECASE),
    "azure": re.compile(r"(?<![a-z0-9])(?:microsoft\s+azure|azure(?!\s+(?:blob|storage)(?![a-z0-9])))(?![a-z0-9])", re.IGNORECASE),
}

_SKILL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "rest api": ("restful api", "restful apis", "rest apis", "restful web services", "restful", "rest"),
    "rest apis": ("restful api", "restful apis", "rest api", "restful web services", "restful"),
    "restful": ("rest api", "rest apis", "restful api", "restful apis", "restful web services"),
    "restful api": ("rest api", "rest apis", "restful apis", "restful web services", "restful"),
    "postgresql": ("postgres", "psql", "pg"),
    "postgres": ("postgresql", "psql"),
    "nosql": ("mongodb", "mongo", "dynamodb", "cassandra", "redis"),
    "mongodb": ("mongo",),
    "ci/cd": ("ci / cd", "gitlab ci", "github actions", "jenkins", "circleci", "continuous integration"),
    "kubernetes": ("k8s",),
    "javascript": ("js", "ecmascript", "es6"),
    "typescript": ("ts",),
    "python": ("py", "python3"),
    "node.js": ("nodejs", "node js"),
    "react": ("react.js", "reactjs"),
    "react.js": ("react", "reactjs"),
    "react js": ("react", "react.js", "reactjs"),
    "aws": ("amazon web services",),
    "gcp": ("google cloud", "google cloud platform"),
    "azure": ("microsoft azure",),
    "sql": ("mysql", "postgresql", "postgres", "sqlite", "sql server", "oracle sql", "tsql", "pl/sql"),
    "docker": ("containerized", "containerised", "containers", "dockerfile"),
    "terraform": ("iac", "infrastructure as code"),
    "microservices": ("microservice", "micro-services"),
    "spring boot": ("spring boot 2", "spring boot 3", "springboot", "java springboot"),
    "spring boot 2": ("spring boot", "springboot", "java springboot"),
    "java springboot": ("spring boot", "springboot"),
    "kafka": ("apache kafka",),
    "oauth2": ("oauth", "jwt", "oidc", "sso"),
    "pytest": ("unittest", "automated test", "unit test"),
    "llm": ("large language model", "genai", "generative ai", "rag", "langchain", "langgraph"),
    "ai": ("ai agents", "ai-enabled", "genai", "generative ai", "llm", "machine learning"),
    "machine learning": ("ml", "deep learning", "scikit-learn", "pytorch", "tensorflow"),
    "go": ("golang",),
    "golang": ("go",),
    "c++": ("cpp",),
    "c#": ("csharp", ".net"),
    "software engineering": ("software engineer", "software developer", "sde", "software development"),
    "data engineering": ("data engineer", "etl", "data pipeline", "data pipelines"),
    "analytics": ("pandas", "data analysis", "business intelligence", "tableau", "power bi", "looker"),
}

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "will", "would", "could", "should", "into", "over",
    "under", "about", "across", "their", "your", "our", "you", "they", "them",
    "who", "what", "when", "where", "which", "while", "been", "being", "more",
    "most", "other", "than", "then", "also", "such", "well", "work", "working",
    "experience", "years", "year", "role", "team", "company", "strong", "ability",
    "skills", "skill", "using", "based", "including", "within", "both", "ensure",
    "new", "all", "can", "may", "must", "etc", "per", "via", "like", "high",
    "good", "excellent", "great", "responsibilities", "requirements", "preferred",
    "qualifications", "minimum", "bonus", "plus", "nice", "required",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@lru_cache(maxsize=512)
def _compiled_term_re(cand: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(cand) + r"(?![a-z0-9])")


def _term_in_text(term: str, text_lower: str) -> bool:
    """Word-boundary match supporting known engineering synonyms & narrow cloud checks."""
    t = term.strip().lower()
    if not t:
        return False
    # Broad cloud check: mentioning ONLY "AWS S3" does NOT satisfy broad "AWS" requirement!
    if t in _BROAD_CLOUD_RE:
        if _BROAD_CLOUD_RE[t].search(text_lower):
            return True
        subservices = _CLOUD_INFRA_SERVICES.get(t, ())
        hits = sum(1 for svc in subservices if _compiled_term_re(svc).search(text_lower))
        return hits >= 2
    candidates = (t, *_SKILL_SYNONYMS.get(t, ()))
    for cand in candidates:
        c = cand.strip().lower()
        if c and _compiled_term_re(c).search(text_lower) is not None:
            return True
    return False


def _has_partial_cloud_mention(term: str, text_lower: str) -> bool:
    """Return True when candidate mentions a single narrow sub-service (e.g. 'AWS S3')."""
    t = term.strip().lower()
    if t not in _CLOUD_INFRA_SERVICES:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text_lower))


def _detect_primary_title_stacks(title: str) -> list[tuple[str, tuple[str, ...]]]:
    """Extract explicit primary languages/platforms named in a JD title."""
    t = title or ""
    found: list[tuple[str, tuple[str, ...]]] = []
    for label, regex, tokens in _PRIMARY_STACK_REGEXES:
        if regex.search(t):
            found.append((label, tokens))
    return found


def _detect_role_family(title: str, description: str = "") -> str:
    t_str = title or ""
    # Title takes highest priority; word-boundary regex prevents "sales" matching "salesforce".
    for fam, regex in _ROLE_FAMILY_REGEXES:
        if regex.search(t_str):
            return fam
    # Fallback to opening of description
    d_str = (description or "")[:600]
    for fam, regex in _ROLE_FAMILY_REGEXES:
        if regex.search(d_str):
            return fam
    return "other"


def _detect_candidate_role_family(structured_resume: dict[str, Any], headline: str = "") -> str:
    exp_list = structured_resume.get("experience") or []
    recent_titles = " ".join(
        str(e.get("title") or "") for e in exp_list[:2] if isinstance(e, dict)
    )
    summary = str(structured_resume.get("summary") or "")[:300]
    probe = f"{headline} {recent_titles}".strip()
    if probe:
        fam = _detect_role_family(probe, summary)
        if fam != "other":
            return fam
    return _detect_role_family(summary)


def _split_jd_sections(description: str) -> tuple[str, str]:
    """Split JD text into `(required_section, preferred_section)` deterministically."""
    text = description or ""
    if not text.strip():
        return "", ""

    pref_markers = re.compile(
        r"(?:^|\n)\s*(?:#+\s*)?(?:preferred|nice to have|bonus|good to have|desired|plus)\s*(?:qualifications|skills|experience)?\s*:?",
        re.IGNORECASE,
    )
    m = pref_markers.search(text)
    if m:
        return text[: m.start()], text[m.start() :]
    return text, ""


def _parse_years_range(title: str, description: str, job: Job) -> tuple[float | None, float | None]:
    min_y: float | None = (
        float(job.experience_min_years)
        if getattr(job, "experience_min_years", None) is not None
        else None
    )
    max_y: float | None = (
        float(job.experience_max_years)
        if getattr(job, "experience_max_years", None) is not None
        else None
    )
    if min_y is not None:
        return min_y, max_y

    blob = f"{title}\n{description}"
    range_m = re.search(
        r"\b(\d{1,2})\s*(?:\+|plus)?\s*(?:to|-|–|—)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b",
        blob,
        re.IGNORECASE,
    )
    if range_m:
        lo, hi = float(range_m.group(1)), float(range_m.group(2))
        if 0 <= lo <= hi <= 25:
            return lo, hi

    single_m = re.search(
        r"\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:relevant\s+|hands-on\s+)?(?:experience|exp)\b",
        blob,
        re.IGNORECASE,
    )
    if single_m:
        lo = float(single_m.group(1))
        if 0 <= lo <= 20:
            return lo, None
    return min_y, max_y


def _dedupe_skills(skills: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in skills:
        clean = str(s or "").strip()
        if not clean or len(clean) > 40:
            continue
        k = clean.lower()
        if k not in seen:
            seen.add(k)
            out.append(clean)
    return out


# ---------------------------------------------------------------------------
# Layer 1 — Cached Structured JD Parsing (`jobs.jd_requirements`)
# ---------------------------------------------------------------------------

def parse_jd_requirements_deterministic(job: Job) -> dict[str, Any]:
    title = str(getattr(job, "title", "") or "")
    description = str(getattr(job, "description", "") or "")
    job_skills = [str(s).strip() for s in (getattr(job, "skills", None) or []) if str(s).strip()]

    role_family = _detect_role_family(title, description)
    min_y, max_y = _parse_years_range(title, description, job)
    req_text, pref_text = _split_jd_sections(description)

    title_skills = _dedupe_skills(extract_skills(title, max_skills=8))
    req_extracted = _dedupe_skills(extract_skills(req_text, max_skills=14))
    pref_skills = _dedupe_skills(extract_skills(pref_text, max_skills=10)) if pref_text else []

    # Never evict a skill that appears in the job title or required section just because
    # it is also mentioned inside "Preferred Qualifications".
    mandatory_lower = {s.lower() for s in [*title_skills, *req_extracted]}
    pref_only_lower = {s.lower() for s in pref_skills} - mandatory_lower

    required_skills = _dedupe_skills(
        [
            *title_skills,
            *[s for s in job_skills if s.lower() not in pref_only_lower],
            *req_extracted,
        ]
    )[:12]

    req_lower = {s.lower() for s in required_skills}
    preferred_skills = [s for s in pref_skills if s.lower() not in req_lower][:8]

    return {
        "version": _JD_REQ_VERSION,
        "role_family": role_family,
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "min_years": min_y,
        "max_years": max_y,
        "source": "deterministic",
    }


def _is_valid_jd_cache(cached: Any) -> bool:
    return (
        isinstance(cached, dict)
        and int(cached.get("version") or 1) >= _JD_REQ_VERSION
        and bool(cached.get("role_family"))
        and isinstance(cached.get("required_skills"), list)
    )


def parse_jd_requirements(job: Job) -> dict[str, Any]:
    """Return cached `job.jd_requirements` if valid, otherwise parse deterministically."""
    cached = getattr(job, "jd_requirements", None)
    if _is_valid_jd_cache(cached):
        return cached
    return parse_jd_requirements_deterministic(job)


async def ensure_jd_requirements_cached(db: AsyncSession | None, job: Job) -> dict[str, Any]:
    """Parse once per job (Gemini free tier when configured, else regex) and cache in PostgreSQL."""
    cached = getattr(job, "jd_requirements", None)
    if _is_valid_jd_cache(cached):
        return cached

    parsed = parse_jd_requirements_deterministic(job)

    settings = get_settings()
    desc = (getattr(job, "description", "") or "").strip()
    if settings.gemini_api_key and len(desc) >= 80:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key)
            prompt = (
                "Extract structured requirements from this job posting. Return ONLY JSON.\n"
                f"Title: {job.title}\n"
                f"Description:\n{desc[:3500]}\n\n"
                'Schema: {"role_family": "backend|fullstack|frontend|mobile|data|devops|qa|security|support|enterprise_erp|sales_ops|product|other", '
                '"required_skills": ["..."], "preferred_skills": ["..."], "min_years": number|null, "max_years": number|null}'
            )
            resp = client.models.generate_content(
                model=settings.gemini_model or "gemini-2.0-flash",
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.0),
            )
            m = re.search(r"\{.*\}", (getattr(resp, "text", None) or ""), re.S)
            if m:
                data = json.loads(m.group(0))
                rf = str(data.get("role_family") or parsed["role_family"]).strip().lower()
                if rf not in _FAMILY_LABELS:
                    rf = parsed["role_family"]
                req_s = _dedupe_skills(list(data.get("required_skills") or []))[:12]
                pref_s = _dedupe_skills(list(data.get("preferred_skills") or []))[:8]
                parsed = {
                    "version": _JD_REQ_VERSION,
                    "role_family": rf,
                    "required_skills": req_s or parsed["required_skills"],
                    "preferred_skills": pref_s or parsed["preferred_skills"],
                    "min_years": data.get("min_years") if isinstance(data.get("min_years"), (int, float)) else parsed["min_years"],
                    "max_years": data.get("max_years") if isinstance(data.get("max_years"), (int, float)) else parsed["max_years"],
                    "source": "gemini",
                }
        except Exception:
            pass

    if db is not None and hasattr(job, "jd_requirements"):
        try:
            job.jd_requirements = parsed
            await db.commit()
        except Exception:
            await db.rollback()
    return parsed


# ---------------------------------------------------------------------------
# Layer 2 — Pure-Python TF-IDF Cosine Similarity (₹0, <2ms)
# ---------------------------------------------------------------------------

def _light_stem(tok: str) -> str:
    """Tiny suffix normalizer so 'testing'/'tested'/'tests' and 'services'/'service' match cleanly."""
    t = tok.strip().lower()
    if len(t) <= 4:
        return t
    for suf in ("ization", "ation", "ment", "ness", "ing", "ies", "ed", "es", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            if suf == "ies":
                return t[:-3] + "y"
            return t[: -len(suf)]
    return t


def _tokenize_for_tfidf(text: str) -> list[str]:
    low = re.sub(r"[^a-z0-9+/.-]+", " ", (text or "").lower())
    unigrams = [
        _light_stem(tok)
        for tok in low.split()
        if len(tok) >= 2 and tok not in _STOP_WORDS and not tok.isdigit()
    ]
    bigrams = [f"{unigrams[i]}_{unigrams[i + 1]}" for i in range(len(unigrams) - 1)]
    return unigrams + bigrams


def _build_tfidf_vector(text: str) -> tuple[Counter[str], float, Counter[str], float]:
    """Precompute sublinear TF unigram/bigram Counters and L2 norms once per document."""
    toks = _tokenize_for_tfidf(text)
    if not toks:
        return Counter(), 0.0, Counter(), 0.0

    tf_u: Counter[str] = Counter()
    tf_b: Counter[str] = Counter()
    for t in toks:
        if "_" in t:
            tf_b[t] += 1
        else:
            tf_u[t] += 1

    def _norm(c: Counter[str]) -> float:
        return math.sqrt(sum((1.0 + math.log(v)) ** 2 for v in c.values())) if c else 0.0

    return tf_u, _norm(tf_u), tf_b, _norm(tf_b)


def _cosine_from_vectors(
    vec_a: tuple[Counter[str], float, Counter[str], float],
    vec_b: tuple[Counter[str], float, Counter[str], float],
) -> float:
    tf_a, na, bg_a, bna = vec_a
    tf_b, nb, bg_b, bnb = vec_b
    if not tf_a or not tf_b or na <= 0 or nb <= 0:
        return 0.0

    def _dot(ca: Counter[str], cb: Counter[str]) -> float:
        if len(ca) > len(cb):
            ca, cb = cb, ca
        return sum((1.0 + math.log(v)) * (1.0 + math.log(cb[t])) for t, v in ca.items() if t in cb)

    uni_cos = _dot(tf_a, tf_b) / (na * nb)
    bg_cos = (_dot(bg_a, bg_b) / (bna * bnb)) if (bg_a and bg_b and bna > 0 and bnb > 0) else 0.0
    return min(1.0, uni_cos * 0.85 + bg_cos * 0.35)


def _tfidf_cosine_similarity(doc_a: str, doc_b: str) -> float:
    """Sublinear TF cosine similarity with unigram + bigram overlap (no inverted 2-doc IDF penalty!)."""
    return _cosine_from_vectors(_build_tfidf_vector(doc_a), _build_tfidf_vector(doc_b))


# Bounded in-memory LRU cache for parsed JD requirements + precomputed TF-IDF vector + title stacks.
# Cuts repeated shortlist scoring from ~4s down to <150ms without losing any accuracy.
_JD_ENTRY_CACHE: OrderedDict[
    tuple[str, str],
    tuple[dict[str, Any], tuple[Counter[str], float, Counter[str], float], list[tuple[str, tuple[str, ...]]], bool],
] = OrderedDict()
_JD_ENTRY_CACHE_MAX = 6000


_ROLE_SECTION_START_RE = re.compile(
    r"(?:^|\n)\s*(?:#+\s*)?(?:job\s+description|role\s+overview|about\s+the\s+role|position\s+summary|"
    r"key\s+responsibilit(?:y|ies)|responsibilit(?:y|ies)|what\s+you(?:'ll|\s+will)\s+do|"
    r"your\s+role|qualifications|requirements|required\s+skills|skills\s+(?:and|&)\s+experience|"
    r"who\s+you\s+are|what\s+we(?:'re|\s+are)\s+looking\s+for)\b",
    re.IGNORECASE,
)


def extract_role_focused_jd_text(description: str | None, max_chars: int = 2200) -> str:
    """Skip generic 'About the Company' boilerplate so semantic matching focuses on actual role & skills."""
    text = (description or "").strip()
    if not text:
        return ""
    if len(text) > 1200:
        m = _ROLE_SECTION_START_RE.search(text)
        if m and m.start() >= 250 and m.start() < len(text) - 300:
            return text[m.start(): m.start() + max_chars].strip()
    return text[:max_chars]


def _get_cached_jd_bundle(
    job: Job,
) -> tuple[dict[str, Any], tuple[Counter[str], float, Counter[str], float], list[tuple[str, tuple[str, ...]]], bool]:
    job_id = str(getattr(job, "id", "") or "")
    title = str(getattr(job, "title", "") or "")
    desc = str(getattr(job, "description", "") or "")
    skills = getattr(job, "skills", None) or []
    cache_sig = f"{_JD_REQ_VERSION}|{len(title)}|{len(desc)}|{len(skills)}|{hash(title)}"
    cache_key = (job_id, cache_sig) if job_id else None

    if cache_key is not None:
        hit = _JD_ENTRY_CACHE.get(cache_key)
        if hit is not None:
            _JD_ENTRY_CACHE.move_to_end(cache_key)
            return hit

    jd_req = parse_jd_requirements(job)
    # Focus on actual role responsibilities & skills (skips long 'About the Company' headers & EEO footers).
    role_desc = extract_role_focused_jd_text(desc, max_chars=2200)
    jd_vec = _build_tfidf_vector(f"{title}\n{role_desc}")
    title_stacks = _detect_primary_title_stacks(title)
    title_is_senior = bool(_SENIOR_LEVEL_TITLE_RE.search(title))
    bundle = (jd_req, jd_vec, title_stacks, title_is_senior)
    if cache_key is not None:
        _JD_ENTRY_CACHE[cache_key] = bundle
        if len(_JD_ENTRY_CACHE) > _JD_ENTRY_CACHE_MAX:
            _JD_ENTRY_CACHE.popitem(last=False)
    return bundle


def prepare_candidate_context(
    structured_resume: dict[str, Any],
    *,
    profile: CandidateProfile | None = None,
    candidate_years: float | None = None,
    headline: str | None = None,
) -> dict[str, Any]:
    """Precompute resume text corpora, role family, metrics, and TF-IDF vector ONCE per batch."""
    summary_text, exp_text, proj_text, skills_text = _extract_section_corpora(structured_resume)

    # Guard: if a default/plain-text resume lost its section headers (e.g., after Set as Default
    # or headerless PDF copy-paste), recover Summary / Skills / Experience bullets from raw text
    # so skills like Spring Boot, Kafka, Microservices, and Docker are NEVER silently wiped out!
    raw_fallback = (profile.resume_extracted_text or "").strip() if profile is not None else ""
    if (len(exp_text.strip()) + len(proj_text.strip()) + len(summary_text.strip()) < 200) and len(raw_fallback) >= 200:
        rec_summary: list[str] = []
        rec_exp: list[str] = []
        rec_skills: list[str] = []
        for ln in raw_fallback.splitlines():
            s = ln.strip()
            if not s:
                continue
            if re.match(r"^(?:technical\s+)?skills\s*:", s, re.I):
                rec_skills.append(re.sub(r"^(?:technical\s+)?skills\s*:\s*", "", s, flags=re.I))
            elif s.startswith(("-", "•", "*")):
                rec_exp.append(s.lstrip("-•* ").strip())
            else:
                rec_summary.append(s)
        if not summary_text.strip() and rec_summary:
            summary_text = " ".join(rec_summary)
        if not exp_text.strip() and rec_exp:
            exp_text = "\n".join(rec_exp)
        elif not exp_text.strip() and not rec_exp:
            exp_text = raw_fallback
        if rec_skills:
            skills_text = ", ".join(filter(None, [skills_text, *rec_skills]))

    exp_low = exp_text.lower()
    proj_low = proj_text.lower()
    skills_low = skills_text.lower()
    summary_low = summary_text.lower()
    full_resume_text = "\n".join([summary_text, exp_text, proj_text, skills_text]).strip()
    full_low = f"{summary_low}\n{exp_low}\n{proj_low}\n{skills_low}"
    proven_corpus = f"{exp_low}\n{proj_low}"
    has_proj_metrics = bool(re.search(r"\b\d+(?:\.\d+)?%|\b\d+\s*(?:ms|s|rps|users)\b", proj_text, re.I))

    eff_headline = headline or (profile.headline if profile else "") or ""
    cand_doc = f"{eff_headline}\n{summary_text}\n{exp_text[:2500]}\n{proj_text[:1000]}"
    cand_vec = _build_tfidf_vector(cand_doc) if full_resume_text else (Counter(), 0.0, Counter(), 0.0)

    eff_years = (
        float(candidate_years)
        if candidate_years is not None
        else float((profile.total_experience_years if profile else 0.0) or 0.0)
    )
    cand_family = _detect_candidate_role_family(structured_resume, eff_headline)

    metric_hits = len(
        re.findall(
            r"\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\s*(?:ms|s|minutes|mins|hours|hrs|users|req|rps|lpa|k|m)\b",
            exp_text + "\n" + proj_text,
            re.IGNORECASE,
        )
    )
    impact_score = min(10, 2 + metric_hits * 2) if (exp_text or proj_text) else (2 if metric_hits else 0)

    contact = structured_resume.get("contact") or {}
    fmt_score = 0
    if contact.get("email") or structured_resume.get("email"):
        fmt_score += 2
    if summary_text.strip():
        fmt_score += 2
    if skills_text.strip():
        fmt_score += 2
    if exp_text.strip():
        fmt_score += 2
    if (structured_resume.get("education") or []) and (
        structured_resume.get("projects") or [] or structured_resume.get("certifications") or []
    ):
        fmt_score += 2
    elif structured_resume.get("education") or []:
        fmt_score += 1
    formatting_score = min(10, fmt_score)

    return {
        "exp_low": exp_low,
        "proj_low": proj_low,
        "skills_low": skills_low,
        "summary_low": summary_low,
        "full_low": full_low,
        "proven_corpus": proven_corpus,
        "full_resume_text": full_resume_text,
        "has_proj_metrics": has_proj_metrics,
        "cand_vec": cand_vec,
        "eff_years": eff_years,
        "cand_family": cand_family,
        "metric_hits": metric_hits,
        "impact_score": impact_score,
        "formatting_score": formatting_score,
        "term_cache": {},  # (bucket, term_lower) -> bool, memoized across 1,000+ jobs
        "partial_cloud_cache": {},
    }


def _ctx_has_term(ctx: dict[str, Any], bucket: str, term: str) -> bool:
    t = term.strip().lower()
    if not t:
        return False
    tc = ctx["term_cache"]
    key = (bucket, t)
    hit = tc.get(key)
    if hit is not None:
        return hit
    res = _term_in_text(t, ctx[bucket])
    tc[key] = res
    return res


def _ctx_has_partial_cloud(ctx: dict[str, Any], term: str) -> bool:
    t = term.strip().lower()
    if t not in _CLOUD_INFRA_SERVICES:
        return False
    pc = ctx["partial_cloud_cache"]
    hit = pc.get(t)
    if hit is not None:
        return hit
    res = _has_partial_cloud_mention(t, ctx["full_low"])
    pc[t] = res
    return res


# ---------------------------------------------------------------------------
# Layer 2 + Layer 3 — Single Source of Truth `compute_ats_score`
# ---------------------------------------------------------------------------

def _extract_section_corpora(structured_resume: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return `(summary_text, exp_bullets_text, projects_text, skills_only_text)`."""
    summary_text = str(structured_resume.get("summary") or "")

    exp_bullets: list[str] = []
    for e in (structured_resume.get("experience") or []):
        if isinstance(e, dict):
            exp_bullets.append(str(e.get("title") or ""))
            exp_bullets.extend(str(b) for b in (e.get("bullets") or []))
    if not exp_bullets:
        exp_bullets = [str(b) for b in (structured_resume.get("experience_bullets") or [])]
    exp_text = "\n".join(exp_bullets)

    proj_lines: list[str] = []
    for p in (structured_resume.get("projects") or []):
        if isinstance(p, dict):
            proj_lines.append(str(p.get("name") or ""))
            proj_lines.append(str(p.get("tech_stack") or ""))
            proj_lines.extend(str(b) for b in (p.get("bullets") or []))
    proj_text = "\n".join(proj_lines)

    skill_items: list[str] = []
    raw_skills = structured_resume.get("skills") or []
    for item in raw_skills:
        if isinstance(item, dict):
            skill_items.extend(str(s) for s in (item.get("items") or []))
        else:
            skill_items.append(str(item))
    if not skill_items:
        skill_items = [str(s) for s in (structured_resume.get("skills_flat") or [])]
    skills_text = ", ".join(skill_items)

    return summary_text, exp_text, proj_text, skills_text


def compute_ats_score(
    structured_resume: dict[str, Any],
    job: Job,
    *,
    profile: CandidateProfile | None = None,
    candidate_years: float | None = None,
    headline: str | None = None,
    candidate_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the authoritative 3-layer Hybrid ATS score (0–100)."""
    jd_req, jd_vec, title_stacks, title_is_senior = _get_cached_jd_bundle(job)
    req_skills: list[str] = jd_req.get("required_skills") or []
    pref_skills: list[str] = jd_req.get("preferred_skills") or []
    jd_family: str = str(jd_req.get("role_family") or "other")
    min_years: float | None = jd_req.get("min_years")
    max_years: float | None = jd_req.get("max_years")

    ctx = (
        candidate_ctx
        if candidate_ctx is not None
        else prepare_candidate_context(
            structured_resume,
            profile=profile,
            candidate_years=candidate_years,
            headline=headline,
        )
    )
    full_resume_text = ctx["full_resume_text"]
    has_proj_metrics = ctx["has_proj_metrics"]

    # 1. Required Must-Have Skills (40 pts) with Proof-of-Use weighting
    matched_with_proof: list[str] = []
    skills_without_bullet_proof: list[str] = []
    partial_cloud_notes: list[str] = []
    missing_required: list[str] = []
    missing_preferred: list[str] = []

    weighted_sum = 0.0
    for kw in req_skills:
        if _ctx_has_term(ctx, "exp_low", kw):
            weighted_sum += 1.0
            matched_with_proof.append(kw)
        elif _ctx_has_term(ctx, "proj_low", kw):
            weighted_sum += 0.85 if has_proj_metrics else 0.75
            matched_with_proof.append(kw)
        elif _ctx_has_term(ctx, "skills_low", kw) or _ctx_has_term(ctx, "summary_low", kw):
            weighted_sum += 0.4
            skills_without_bullet_proof.append(kw)
        elif _ctx_has_partial_cloud(ctx, kw):
            # Single narrow sub-service (e.g. "AWS S3") earns 0.30x partial credit, NOT full proof!
            weighted_sum += 0.30
            skills_without_bullet_proof.append(kw)
            partial_cloud_notes.append(kw.upper())
        else:
            missing_required.append(kw)

    pref_hits = 0
    for kw in pref_skills:
        if _ctx_has_term(ctx, "full_low", kw):
            pref_hits += 1
        else:
            missing_preferred.append(kw)

    # 2. Semantic Role & Responsibility Fit (25 pts)
    cosine = _cosine_from_vectors(ctx["cand_vec"], jd_vec)
    # Calibrated on stem-normalized unigram+bigram cosine against desc[:1500]:
    # ~0.05 (mismatch -> 5/25) up to ~0.24+ (thoroughly tailored resume -> 25/25).
    semantic_fit = round(min(25.0, max(1.0, (cosine / 0.24) * 25.0))) if full_resume_text else 0

    if req_skills:
        req_ratio = weighted_sum / len(req_skills)
        # 36 pts for required skills + up to 4 pts bonus for preferred skills
        pref_bonus = (4.0 * pref_hits / len(pref_skills)) if pref_skills else 4.0 * req_ratio
        req_score = round(min(40.0, 36.0 * req_ratio + pref_bonus))
    else:
        # NEVER award free 30/40 points when a job posting has zero detected required skills!
        req_score = round(min(12.0, (cosine / 0.30) * 12.0)) if full_resume_text else 0

    # 3. Experience & Recency Fit (15 pts)
    eff_years = ctx["eff_years"]
    if min_years is None:
        exp_pts = 12 if eff_years >= 1 else 9
    elif eff_years >= min_years:
        if max_years is not None and eff_years > max_years + 3:
            exp_pts = 11  # slightly overqualified
        else:
            exp_pts = 12
    elif eff_years >= 0.75 * min_years:
        exp_pts = 9
    elif eff_years >= 0.5 * min_years:
        exp_pts = 6
    else:
        exp_pts = 3

    cand_family = ctx["cand_family"]
    families_compatible = (
        cand_family == jd_family
        or jd_family == "other"
        or cand_family == "other"
        or frozenset({cand_family, jd_family}) in _COMPATIBLE_FAMILY_PAIRS
    )
    recency_bonus = 3 if (cand_family == jd_family or jd_family == "other") else (
        2 if families_compatible else (
            1 if (cand_family in _TECH_FAMILIES and jd_family in _TECH_FAMILIES) else 0
        )
    )
    experience_score = min(15, exp_pts + recency_bonus)

    # 4. Impact & Measurable Outcomes (10 pts)
    metric_hits = ctx["metric_hits"]
    impact_score = ctx["impact_score"]

    # 5. ATS Readability & Completeness (10 pts)
    formatting_score = ctx["formatting_score"]

    raw_total = max(0, min(100, req_score + semantic_fit + experience_score + impact_score + formatting_score))

    # ------------------------------------------------------------------
    # Layer 3 — Strict Skill-Overlap, Cross-Track & Primary-Stack Reality Caps
    # ------------------------------------------------------------------
    cap_applied: str | None = None
    hard_gaps: list[str] = []
    capped_total = raw_total
    effective_matched_count = len(matched_with_proof) + sum(
        1 for s in skills_without_bullet_proof if s.upper() not in partial_cloud_notes
    )
    required_overlap_ratio = (
        (effective_matched_count + 0.30 * len(partial_cloud_notes)) / len(req_skills)
        if req_skills
        else 0.0
    )

    # Strict mathematical caps based on actual required skill overlap (zero false 92% matches!)
    if req_skills:
        match_desc = (
            f"{effective_matched_count}/{len(req_skills)} required skills matched"
            if (effective_matched_count > 0 or not partial_cloud_notes)
            else f"only partial {', '.join(partial_cloud_notes[:2])} mention out of {len(req_skills)} required"
        )
        if required_overlap_ratio == 0.0:
            if capped_total > 35:
                capped_total = 35
            cap_applied = "Low Match — Missing core required skills."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.30:
            if capped_total > 49:
                capped_total = 49
            cap_applied = f"Weak Match — {match_desc}."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.50:
            if capped_total > 64:
                capped_total = 64
            cap_applied = f"Partial Match — {match_desc}."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.75:
            if capped_total > 79:
                capped_total = 79
            cap_applied = f"Moderate Match — {match_desc}."
            hard_gaps.append(cap_applied)
    else:
        # No required technical skills parsed from JD: cap conservatively so non-tech jobs never inflate!
        if jd_family == "other" and cand_family in _TECH_FAMILIES:
            capped_total = min(capped_total, 36)
            cap_applied = "Insufficient role overlap — no matching engineering skills found."
            hard_gaps.append(cap_applied)
        else:
            capped_total = min(capped_total, 58)
            cap_applied = "Limited skill details on posting — score capped conservatively."
            hard_gaps.append(cap_applied)

    # A. Non-tech vs Tech role mismatch (e.g. Sales / HR / Merchandiser / Technician vs Software Engineer)
    is_role_mismatch = (
        (
            jd_family != "other"
            and cand_family != "other"
            and (
                (jd_family == "sales_ops" and cand_family in _TECH_FAMILIES)
                or (cand_family == "sales_ops" and jd_family in _TECH_FAMILIES)
            )
        )
        or (not req_skills and jd_family == "other" and cand_family in _TECH_FAMILIES)
    )
    if is_role_mismatch:
        capped_total = min(max(0, capped_total - 10), 42)
        if jd_family == "other":
            msg = f"Role mismatch: no matching {_FAMILY_LABELS.get(cand_family, cand_family)} requirements detected on this posting."
        else:
            msg = f"Role mismatch: JD is {_FAMILY_LABELS.get(jd_family, jd_family)}, outside your {_FAMILY_LABELS.get(cand_family, cand_family)} background."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    # B. Enterprise ERP (SAP / ABAP / Salesforce / ServiceNow / Workday) mismatch
    is_track_mismatch = False
    if jd_family == "enterprise_erp" and cand_family != "enterprise_erp":
        erp_core = _TRACK_CORE_SKILLS["enterprise_erp"]
        erp_hits = sum(1 for tok in erp_core if _ctx_has_term(ctx, "full_low", tok))
        if erp_hits == 0:
            is_track_mismatch = True
            capped_total = min(max(0, capped_total - 10), 48)
            msg = f"Platform mismatch: JD requires Enterprise ERP ({_FAMILY_LABELS['enterprise_erp']}), not found in your resume."
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg
    elif not families_compatible and not is_role_mismatch and jd_family in _TRACK_CORE_SKILLS:
        # C. Cross-track engineering mismatch (e.g. Backend vs Data / DevOps / Mobile / Frontend / QA / Security / Product)
        core_tokens = _TRACK_CORE_SKILLS[jd_family]
        proven_track_hits = sum(1 for tok in core_tokens if _ctx_has_term(ctx, "proven_corpus", tok))
        if proven_track_hits < 2:
            is_track_mismatch = True
            track_cap = 50 if jd_family == "product" else (52 if jd_family in {"data", "devops", "mobile", "security"} else 56)
            capped_total = min(max(0, capped_total - 10), track_cap)
            msg = (
                f"Role track mismatch: JD targets {_FAMILY_LABELS.get(jd_family, jd_family)}, "
                f"while your experience centers on {_FAMILY_LABELS.get(cand_family, cand_family)}."
            )
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg

    # D. Explicit Primary Title Stack Mismatch (e.g. Java dev vs "Golang Engineer" / "Sr. React Developer")
    is_stack_mismatch = False
    if title_stacks:
        matched_title_stacks = [
            label
            for label, tokens in title_stacks
            if any(_ctx_has_term(ctx, "full_low", tok) for tok in tokens)
        ]
        if not matched_title_stacks:
            is_stack_mismatch = True
            missing_names = ", ".join(label for label, _ in title_stacks[:3])
            capped_total = min(max(0, capped_total - 10), 54)
            msg = f"Primary stack mismatch: JD focuses on {missing_names}, which is not demonstrated in your resume."
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg

    if len(missing_required) >= 2:
        if capped_total > 74:
            capped_total = 74
        gap_list = ", ".join(missing_required[:5])
        msg = f"{len(missing_required)} missing must-have skills ({gap_list})."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    is_exp_mismatch = False
    title_str = str(getattr(job, "title", "") or "")
    if min_years is not None and min_years >= 2.0:
        exp_gap = min_years - eff_years
        if exp_gap >= 5.0:
            # Major seniority gap (e.g. 2-3 yrs candidate vs 8+/10+/12+ yrs role)
            is_exp_mismatch = True
            capped_total = min(max(0, capped_total - 15), 42)
            msg = f"Experience mismatch: JD asks for {min_years:g}+ yrs, profile shows {eff_years:g} yrs."
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg
        elif exp_gap >= 3.0 and eff_years < 0.6 * min_years:
            # Significant gap (e.g. 2 yrs vs 5-6+ yrs, 3 yrs vs 6-7+ yrs)
            is_exp_mismatch = True
            capped_total = min(max(0, capped_total - 8), 52)
            msg = f"Experience mismatch: JD asks for {min_years:g}+ yrs, profile shows {eff_years:g} yrs."
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg
        elif eff_years < 0.5 * min_years:
            capped_total = min(capped_total, 58)
            msg = f"Experience deficit: JD asks for {min_years:g}+ yrs, profile shows {eff_years:g} yrs."
            hard_gaps.append(msg)
            if not cap_applied:
                cap_applied = msg
    elif eff_years < 4.5 and title_is_senior:
        # Title-level guard when posting omits explicit years (e.g. Staff/Principal/Director/Eng Manager)
        is_exp_mismatch = True
        capped_total = min(max(0, capped_total - 12), 45)
        msg = f"Seniority mismatch: '{title_str[:48]}' typically requires far more than {eff_years:g} yrs."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    any_mismatch = is_role_mismatch or is_track_mismatch or is_stack_mismatch or is_exp_mismatch

    # Only allow 80–95+ when required_overlap_ratio >= 0.75 AND zero role/track/stack/experience mismatch
    if capped_total >= 80 and (required_overlap_ratio < 0.75 or any_mismatch):
        capped_total = 79

    if required_overlap_ratio == 0.0 and req_skills:
        fit_label = "Low Match — Missing core required skills"
    elif is_role_mismatch:
        fit_label = "Role Mismatch"
    elif is_track_mismatch:
        fit_label = "Different Track"
    elif is_stack_mismatch:
        fit_label = "Stack Mismatch"
    elif is_exp_mismatch:
        fit_label = "Experience Mismatch"
    elif required_overlap_ratio < 0.30 and req_skills:
        fit_label = "Weak Match"
    elif required_overlap_ratio < 0.50 and req_skills:
        fit_label = "Partial Match"
    elif capped_total >= 80:
        fit_label = "Strong Match"
    elif capped_total >= 60:
        fit_label = "Moderate Match"
    else:
        fit_label = "Stretch / Risky"

    why_you_pass: list[str] = []
    if matched_with_proof:
        why_you_pass.append(
            f"Verified proof in experience/projects for {len(matched_with_proof)}/{max(1, len(req_skills))} required skills ({', '.join(matched_with_proof[:5])})."
        )
    else:
        why_you_pass.append("Resume is structured cleanly into ATS-parseable sections.")
    if metric_hits > 0:
        why_you_pass.append(
            f"Strong measurable outcomes ({metric_hits} quantified metrics across your bullets)."
        )
    else:
        why_you_pass.append(f"Experience level ({eff_years:g} yrs) evaluated against role requirements.")

    watch_out_for: list[str] = []
    if is_role_mismatch or is_track_mismatch or is_stack_mismatch:
        watch_out_for.append(hard_gaps[0] if hard_gaps else "Role is outside your primary engineering track.")
    if partial_cloud_notes:
        watch_out_for.append(
            f"Only narrow {', '.join(partial_cloud_notes[:2])} usage found — JD expects broader {', '.join(partial_cloud_notes[:2])} cloud experience."
        )
    if missing_required and len(watch_out_for) < 2:
        watch_out_for.append(
            f"Missing must-have skills (not added to resume): {', '.join(missing_required[:5])}."
        )
    elif skills_without_bullet_proof and len(watch_out_for) < 2:
        watch_out_for.append(
            f"Mention {', '.join(skills_without_bullet_proof[:3])} inside a Work Experience bullet for full 1.0x credit."
        )
    if min_years is not None and eff_years < min_years and len(watch_out_for) < 2:
        watch_out_for.append(f"JD requests {min_years:g}+ years; profile shows {eff_years:g} years.")
    if not watch_out_for:
        watch_out_for.append("No major hard gaps detected — keep your top relevant bullets first.")

    return {
        "overall_score": int(capped_total),
        "score": int(capped_total),  # backwards-compatible alias
        "required_overlap_ratio": round(required_overlap_ratio, 3),
        "fit_label": fit_label,
        "cap_applied": cap_applied,
        "role_family": jd_family,
        "candidate_family": cand_family,
        "is_role_mismatch": is_role_mismatch,
        "is_track_mismatch": is_track_mismatch,
        "is_stack_mismatch": is_stack_mismatch,
        "is_exp_mismatch": is_exp_mismatch,
        "breakdown": {
            "required_skills": int(req_score),
            "semantic_fit": int(semantic_fit),
            "experience": int(experience_score),
            "impact": int(impact_score),
            "formatting": int(formatting_score),
        },
        "jd_requirements": jd_req,
        "matched_keywords": matched_with_proof + [s for s in skills_without_bullet_proof if s.upper() not in partial_cloud_notes],
        "matched_with_proof": matched_with_proof,
        "skills_without_bullet_proof": skills_without_bullet_proof,
        "missing_keywords": missing_required,
        "missing_required": missing_required,
        "missing_preferred": missing_preferred,
        "missing_keyword_count": len(missing_required),
        "hard_gaps": hard_gaps,
        "why_you_pass": why_you_pass[:2],
        "watch_out_for": watch_out_for[:2],
    }
