"""Anonymous Company Interview Experiences & Compensation Insights API."""
from __future__ import annotations

import re
import statistics
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.core.security import get_current_user, get_optional_current_user
from app.db.models import (
    Company,
    CompanyInsight,
    CompanyInsightUpvote,
    ReferralRequest,
    ReferrerVerification,
    User,
)
from app.db.session import get_db
from app.fetchers.utils import INDIA_CITY_ALIASES

router = APIRouter(prefix="/api/v1", tags=["company-insights"])

InterviewOutcome = Literal[
    "Offer Received",
    "Rejected",
    "In Progress",
    "Salary Benchmark Only",
]
InterviewDifficulty = Literal["Easy", "Medium", "Hard"]

_VALID_LOCATIONS: dict[str, str] = {
    **INDIA_CITY_ALIASES,
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "chennai": "Chennai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "noida": "Noida",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "kolkata": "Kolkata",
    "remote": "Remote",
}
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def sanitize_insight_text(raw: str, *, max_len: int = 2000) -> str:
    """Strip HTML tags and normalize whitespace for user-submitted insight copy."""
    cleaned = _HTML_TAG_RE.sub(" ", raw or "")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned[:max_len]


def normalize_insight_location(raw: str) -> str:
    clean = sanitize_insight_text(raw, max_len=80)
    return _VALID_LOCATIONS.get(clean.lower(), clean or "Bengaluru")


def normalize_round_tag(round_name: str) -> str:
    low = (round_name or "").strip().lower()
    if any(tok in low for tok in ("online assessment", "oa", "hackerrank", "codility", "aptitude")):
        return "OA"
    if any(tok in low for tok in ("dsa", "coding", "algorithm", "problem solving", "machine coding")):
        return "DSA"
    if any(tok in low for tok in ("hld", "lld", "system design", "architecture")):
        return "HLD/LLD"
    if any(tok in low for tok in ("hiring manager", "hm ", "managerial", "bar raiser")):
        return "Hiring Manager"
    if any(tok in low for tok in ("hr", "culture", "behavioral", "values")):
        return "HR / Culture"
    return (round_name or "Interview").strip()[:28]


def format_relative_age(dt: datetime, *, now_utc: datetime | None = None) -> str:
    ref = now_utc or datetime.now(timezone.utc)
    dt_utc = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    secs = max(0, int((ref - dt_utc).total_seconds()))
    if secs < 60:
        return "Just now"
    mins = secs // 60
    if mins < 60:
        return f"{mins} min ago" if mins == 1 else f"{mins} mins ago"
    hrs = mins // 60
    if hrs < 24:
        return "1 hour ago" if hrs == 1 else f"{hrs} hours ago"
    days = hrs // 24
    if days < 7:
        return "1 day ago" if days == 1 else f"{days} days ago"
    weeks = days // 7
    if weeks < 5:
        return "1 week ago" if weeks == 1 else f"{weeks} weeks ago"
    months = max(1, days // 30)
    return "1 month ago" if months == 1 else f"{months} months ago"


async def compute_contributor_badge(
    db: AsyncSession,
    *,
    user: User,
    company: Company,
) -> str:
    """Compute an anonymized trust badge without exposing contributor identity."""
    verif = (
        await db.execute(
            select(ReferrerVerification).where(
                ReferrerVerification.user_id == user.id,
                ReferrerVerification.company_id == company.id,
            )
        )
    ).scalar_one_or_none()
    if verif is not None and (
        verif.work_email_verified or verif.verification_status == "approved"
    ):
        return f"Verified {company.name} Employee"

    req_exists = (
        await db.execute(
            select(ReferralRequest.id)
            .where(
                ReferralRequest.candidate_id == user.id,
                ReferralRequest.company_id == company.id,
                ReferralRequest.status.in_(
                    (
                        "open_for_referrers",
                        "claimed_in_progress",
                        "referral_submitted",
                        "expired_refunded",
                    )
                ),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if req_exists is not None:
        return f"Verified {company.name} Candidate"

    return "Anonymous Candidate"


class InterviewRoundItem(BaseModel):
    round: str = Field(..., min_length=1, max_length=80)
    topics: str = Field(..., min_length=1, max_length=400)

    @field_validator("round", "topics", mode="before")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return sanitize_insight_text(str(value), max_len=400)


class CompanyInsightCreate(BaseModel):
    role_title: str = Field(..., min_length=2, max_length=160)
    experience_years: int = Field(..., ge=0, le=30)
    location: str = Field(..., min_length=2, max_length=80)
    interview_outcome: InterviewOutcome
    difficulty: InterviewDifficulty
    rounds_summary: list[InterviewRoundItem] = Field(default_factory=list, max_length=12)
    interview_tips: str = Field(default="", max_length=3000)
    base_ctc_lpa: float | None = Field(default=None, ge=0.0, le=300.0)
    total_ctc_lpa: float | None = Field(default=None, ge=0.0, le=500.0)

    @field_validator("role_title", mode="before")
    @classmethod
    def _clean_role(cls, value: str) -> str:
        return sanitize_insight_text(str(value), max_len=160)

    @field_validator("location", mode="before")
    @classmethod
    def _clean_location(cls, value: str) -> str:
        return normalize_insight_location(str(value))

    @field_validator("interview_tips", mode="before")
    @classmethod
    def _clean_tips(cls, value: str) -> str:
        return sanitize_insight_text(str(value or ""), max_len=3000)

    @model_validator(mode="after")
    def _validate_ctc_and_rounds(self) -> "CompanyInsightCreate":
        if (
            self.base_ctc_lpa is not None
            and self.total_ctc_lpa is not None
            and self.total_ctc_lpa < self.base_ctc_lpa
        ):
            raise ValueError("Total CTC (LPA) cannot be lower than fixed Base CTC (LPA).")
        if (
            self.interview_outcome != "Salary Benchmark Only"
            and len(self.rounds_summary) == 0
            and not self.interview_tips
        ):
            raise ValueError("Please include at least one interview round or preparation tips.")
        return self


class CompanyInsightOut(BaseModel):
    """Strictly anonymized public insight card — zero PII fields permitted."""

    model_config = ConfigDict(extra="forbid")

    id: int
    company_id: UUID
    company_name: str
    contributor_badge: str
    role_title: str
    experience_years: int
    experience_label: str
    location: str
    interview_outcome: str
    difficulty: str
    rounds_summary: list[InterviewRoundItem]
    interview_tips: str
    base_ctc_lpa: float | None = None
    total_ctc_lpa: float | None = None
    helpful_count: int
    upvoted_by_me: bool = False
    created_at: str
    created_at_iso: datetime


class CompanyInsightsSummaryOut(BaseModel):
    company_id: UUID
    company_name: str
    total_entries: int
    min_base_ctc_lpa: float | None = None
    max_base_ctc_lpa: float | None = None
    min_total_ctc_lpa: float | None = None
    median_total_ctc_lpa: float | None = None
    max_total_ctc_lpa: float | None = None
    avg_difficulty: str | None = None
    common_rounds: list[str] = Field(default_factory=list)


class CompanyInsightBenchmarkOut(BaseModel):
    """Clearly labeled India role/tier market estimate shown when 0 verified entries exist."""

    is_estimate: bool = True
    source_label: str = "Estimated India Market Benchmark (Not Employee-Verified)"
    role_title: str
    role_category: str
    experience_band: str
    company_tier_label: str
    min_base_ctc_lpa: float
    max_base_ctc_lpa: float
    min_total_ctc_lpa: float
    max_total_ctc_lpa: float
    typical_difficulty: str
    typical_rounds: list[InterviewRoundItem] = Field(default_factory=list)
    prep_tips: list[str] = Field(default_factory=list)
    disclaimer: str


class CompanyInsightsListResponse(BaseModel):
    summary: CompanyInsightsSummaryOut
    items: list[CompanyInsightOut]
    benchmark: CompanyInsightBenchmarkOut | None = None


_ROLE_CTC_BASELINES: dict[str, tuple[str, float, float, str, list[tuple[str, str]], list[str]]] = {
    "backend": (
        "Backend / Software Engineering",
        10.0,
        18.0,
        "Medium",
        [
            ("OA / Coding Screen", "DSA (arrays, trees, graphs, DP) and SQL/API fundamentals"),
            ("Technical Round 1", "Core language depth, OOP, concurrency, and problem solving"),
            ("System Design / LLD", "REST API design, database schema, caching, and scalability"),
            ("Hiring Manager", "Past architecture decisions, production ownership, and behavioral fit"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Prepare 2 deep-dive stories on latency, reliability, or scale improvements you shipped.",
            "Revise database indexing, transaction isolation, and REST/async messaging patterns.",
            "Keep clean complexity trade-offs ready for both coding and design questions.",
        ],
    ),
    "frontend": (
        "Frontend / UI Engineering",
        9.0,
        16.0,
        "Medium",
        [
            ("Machine Coding / JS", "JavaScript/TypeScript fundamentals, closures, async/await, and DOM"),
            ("Framework Deep-Dive", "React/Angular state management, rendering performance, and accessibility"),
            ("Frontend System Design", "Component architecture, caching, bundle optimization, and web vitals"),
            ("Hiring Manager", "Product collaboration, design handoff, and cross-team ownership"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Practice building a clean, accessible UI widget with debouncing and error states.",
            "Be ready to discuss Core Web Vitals, memoization, and API state patterns.",
        ],
    ),
    "data": (
        "Data / AI / ML Engineering",
        11.0,
        20.0,
        "Medium",
        [
            ("SQL & Python Screen", "Window functions, CTEs, Python scripting, and data manipulation"),
            ("Data Engineering / ML Round", "ETL pipelines, Spark/Airflow, warehousing, or modeling trade-offs"),
            ("Case / Architecture Round", "Schema modeling, data quality checks, latency vs cost design"),
            ("Hiring Manager", "Business impact, metrics ownership, and stakeholder communication"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Brush up on complex SQL joins, partitioning, and skew/performance debugging.",
            "Explain measurable accuracy, cost, or pipeline SLA wins from past work.",
        ],
    ),
    "devops": (
        "DevOps / Cloud / SRE",
        10.0,
        18.0,
        "Medium",
        [
            ("Linux & Networking", "OS fundamentals, DNS, TCP/HTTP, load balancing, and debugging"),
            ("Cloud & Containers", "AWS/GCP/Azure, Docker, Kubernetes, IAM, and Terraform IaC"),
            ("CI/CD & Observability", "Deployment pipelines, monitoring, alerting, SLOs, and incident triage"),
            ("Hiring Manager", "On-call experience, post-mortems, and reliability trade-offs"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Prepare real examples of root cause analysis (RCA) and automation that cut toil.",
            "Review Kubernetes pod lifecycle, networking policies, and rollback strategies.",
        ],
    ),
    "qa": (
        "QA / SDET",
        7.0,
        13.0,
        "Easy",
        [
            ("Testing & Coding Screen", "Basic DSA, scripting (Python/Java), and test case design"),
            ("Automation Round", "Selenium/Playwright/Cypress, API testing, and CI integration"),
            ("Quality Strategy", "Edge-case discovery, regression scoping, and defect triage"),
            ("Hiring Manager", "Release readiness, cross-team collaboration, and ownership"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Highlight flaky-test fixes, coverage gains, or release bugs caught pre-prod.",
            "Revise REST status codes, contract testing, and mocking patterns.",
        ],
    ),
    "security": (
        "Security Engineering",
        11.0,
        20.0,
        "Hard",
        [
            ("Security Fundamentals", "OWASP Top 10, IAM, auth protocols (OAuth2/JWT), and networking"),
            ("Hands-On Threat Scenario", "Vulnerability triage, secure code review, or incident response"),
            ("Architecture Review", "Zero trust, secrets management, cloud hardening, and compliance"),
            ("Hiring Manager", "Risk prioritization and partnering smoothly with product teams"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Practice walking through threat modeling and blast-radius mitigation clearly.",
            "Know practical remediation patterns, not just vulnerability definitions.",
        ],
    ),
    "product": (
        "Product / Program Management",
        12.0,
        22.0,
        "Medium",
        [
            ("Product Sense", "User segmentation, problem framing, and MVP prioritization"),
            ("Execution & Metrics", "North-star metrics, funnel diagnostics, A/B testing, and trade-offs"),
            ("Stakeholder / Case Round", "Cross-functional alignment, roadmap sequencing, and risk handling"),
            ("Leadership Round", "Past launches, conflict resolution, and measurable business outcomes"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Structure every answer around user problem -> metric -> trade-offs -> impact.",
            "Bring 2 crisp launch stories showing measurable adoption or revenue movement.",
        ],
    ),
    "marketing": (
        "Marketing / Media / Brand",
        7.0,
        14.0,
        "Easy",
        [
            ("Recruiter / Screening", "Background, campaign scope, tools, and channel specialization"),
            ("Domain / Case Round", "Media planning, attribution, ROI/ROAS analysis, or audience strategy"),
            ("Stakeholder Round", "Client servicing, cross-team execution, and reporting clarity"),
            ("Hiring Manager", "Portfolio walkthrough, commercial impact, and cultural fit"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Quantify campaign budgets managed, ROAS/CTR lifts, or client retention metrics.",
            "Be ready to walk through one end-to-end campaign from brief to post-campaign report.",
        ],
    ),
    "sales": (
        "Sales / Account Management",
        8.0,
        15.0,
        "Easy",
        [
            ("Screening Call", "Quota attainment, deal size, cycle length, and market focus"),
            ("Roleplay / Pitch Round", "Discovery questions, objection handling, and value positioning"),
            ("Account Strategy", "Pipeline building, forecasting, and executive stakeholder mapping"),
            ("Hiring Manager", "Consistency against targets, resilience, and team fit"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Lead with concrete quota attainment percentages and notable closed/retained accounts.",
            "Ask sharp discovery questions before pitching features during mock calls.",
        ],
    ),
    "general": (
        "General / Cross-Functional",
        7.0,
        13.5,
        "Medium",
        [
            ("Initial Screening", "Role alignment, core experience, and expectations"),
            ("Functional Assessment", "Domain problem solving, practical scenario, or portfolio review"),
            ("Cross-Functional Round", "Collaboration, communication, and execution ownership"),
            ("Hiring Manager", "Track record, problem-solving mindset, and team fit"),
            ("HR Round", "Role expectations, notice period, relocation, compensation discussion, and culture fit"),
        ],
        [
            "Map your top 3 achievements directly to the core responsibilities in the posting.",
            "Use clear STAR framing (Situation, Task, Action, Result) with concrete outcomes.",
        ],
    ),
}


_FAANG_TIER1_COMPANIES = (
    "google", "alphabet", "meta", "facebook", "amazon", "apple", "netflix",
    "microsoft", "uber", "stripe", "databricks", "snowflake", "atlassian",
    "airbnb", "rippling", "confluent", "coinbase", "anthropic", "openai",
    "rubrik", "palo alto networks", "crowdstrike", "mongodb", "elastic",
    "cloudflare", "figma", "notion", "vercel", "doordash", "coupang",
    "linkedin", "nvidia", "salesforce", "adobe", "intuit", "servicenow",
    "goldman sachs", "citadel", "jane street", "tower research", "de shaw",
    "d.e. shaw", "arcesium", "sprinklr", "zeta", "phonepe", "flipkart",
    "razorpay", "swiggy", "meesho", "cred", "groww", "dream11", "sharechat",
    "inmobi", "postman", "browserstack", "zomato", "eternal", "blinkit",
    "zepto", "okta", "datadog", "hubspot", "broadcom", "qualcomm", "arm",
    "texas instruments", "arista", "palantir", "robinhood", "snowflake",
    "splunk", "supabase", "scale ai", "mercor", "mistral", "duolingo",
)

_GLOBAL_MNC_COMPANIES = (
    "oracle", "cisco", "sap", "ibm", "dell", "hp", "hewlett", "intel", "amd",
    "vmware", "paypal", "visa", "mastercard", "jpmorgan", "jp morgan",
    "morgan stanley", "barclays", "citi", "hsbc", "deutsche bank", "ubs",
    "wells fargo", "standard chartered", "dbs", "american express", "amex",
    "fidelity", "blackrock", "bny", "northern trust", "state street",
    "walmart", "target", "lowe's", "lowes", "mckinsey", "bcg", "bain",
    "accenture", "deloitte", "ey ", "pwc", "kpmg", "thomson reuters",
    "nielseniq", "nielsen", "experian", "equifax", "honeywell", "siemens",
    "bosch", "schneider", "philips", "ge ", "general electric", "volvo",
    "mercedes", "sony", "samsung", "lg ", "ericsson", "nokia", "juniper",
    "fortinet", "zscaler", "check point", "netskope", "sentinelone",
    "pure storage", "netapp", "western digital", "micron", "synopsys",
    "cadence", "workday", "twilio", "freshworks", "zoho", "chargebee",
    "druva", "zenoti", "highradius", "mindtickle", "new relic", "sumo logic",
    "harness", "launchdarkly", "mixpanel", "red hat", "teradata", "informatica",
    "dynatrace", "smartsheet", "anaplan", "celonis", "fivetran", "coupa",
    "agoda", "booking", "expedia", "grab", "toast", "wise", "adyen", "revolut",
    "payu", "juspay", "cashfree", "slice", "navi", "acko", "digit",
    "policybazaar", "lenskart", "nykaa", "myntra", "urban company", "scaler",
    "shiprocket", "delhivery", "cars24", "oyo", "the hartford", "hartford", "adp",
    "astrazeneca", "bp ", "h&m", "nike", "adidas", "pepsico", "unilever",
    "procter", "nestle", "coca-cola", "abb", "eaton", "emerson", "cummins",
    "caterpillar", "john deere", "ford", "general motors", "stmicroelectronics",
    "nxp", "analog devices", "marvell", "amd", "applied materials", "lam research",
    "kla", "asml", "verizon", "at&t", "comcast", "bt ", "vodafone", "airtel",
    "jio", "reliance", "tata digital", "hdfc", "icici", "axis bank", "kotak",
)

_IT_SERVICES_COMPANIES = (
    "tcs", "tata consultancy", "infosys", "wipro", "hcltech", "hcl ",
    "tech mahindra", "cognizant", "capgemini", "ltimindtree", "l&t technology",
    "ltts", "persistent", "mphasis", "coforge", "hexaware", "birlasoft",
    "zensar", "kpit", "cyient", "tata elxsi", "sonata", "mastek",
    "happiest minds", "virtusa", "epam", "globallogic", "nagarro", "synechron",
    "publicis sapient", "genpact", "wns", "exl", "mu sigma", "fractal",
    "tiger analytics", "dxc", "atos", "ntt data", "cgi", "unisys", "sutherland",
    "concentrix", "teleperformance", "firstsource", "wipro",
)

_MEDIA_AGENCY_COMPANIES = (
    "wpp", "groupm", "publicis", "omnicom", "dentsu", "ipg", "ogilvy",
    "wavemaker", "mindshare", "essencemediacom", "mediacom", "madison",
)


_FAANG_TIER1_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k.strip()) for k in _FAANG_TIER1_COMPANIES) + r")\b",
    re.IGNORECASE,
)
_GLOBAL_MNC_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k.strip()) for k in _GLOBAL_MNC_COMPANIES) + r")\b",
    re.IGNORECASE,
)
_IT_SERVICES_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k.strip()) for k in _IT_SERVICES_COMPANIES) + r")\b",
    re.IGNORECASE,
)
_MEDIA_AGENCY_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(k.strip()) for k in _MEDIA_AGENCY_COMPANIES) + r")\b",
    re.IGNORECASE,
)


def _classify_company_comp_tier(company: Company) -> tuple[str, float, float, str]:
    """Classify compensation tier by company name with word-boundary regexes (independent of referral fee DB tier).
    Returns `(tier_key, total_multiplier, fixed_base_ratio, human_label)`.
    """
    name = (company.name or "").strip()
    if _FAANG_TIER1_RE.search(name):
        return "faang_tier1", 2.35, 0.65, "Tier-1 Big Tech / Top Product"
    if _MEDIA_AGENCY_RE.search(name):
        return "media_agency", 0.90, 0.86, "Global Media / Agency Group"
    if _IT_SERVICES_RE.search(name):
        return "it_services", 0.65, 0.88, "IT Services / Consulting"
    if _GLOBAL_MNC_RE.search(name):
        return "global_mnc", 1.35, 0.80, "Global Enterprise / MNC"
    db_tier = (getattr(company, "tier", "standard") or "standard").strip().lower()
    if db_tier == "tier_1":
        return "faang_tier1", 2.35, 0.65, "Tier-1 Big Tech / Top Product"
    if db_tier in ("tier_2", "tier_3"):
        return "global_mnc", 1.35, 0.80, "Global Enterprise / MNC"
    return "standard", 1.0, 0.82, "Mid-Market India Estimate"


def _classify_benchmark_role(role_title: str) -> str:
    low = (role_title or "").lower()
    if any(k in low for k in ("product specialist", "gtech", "trust & safety", "trust and safety", "policy", "customer experience", "solutions consultant", "solution consultant", "product manager", "program manager", "project manager", "scrum", "product owner")):
        return "product"
    if any(k in low for k in ("media", "marketing", "brand", "campaign", "seo", "sem", "paid search", "social media", "advertising", "creative", "communications", "pr ", "planner", "strategist")):
        return "marketing"
    if any(k in low for k in ("sales", "account executive", "account manager", "business development", "bdr", "sdr", "revenue")):
        return "sales"
    if any(k in low for k in ("security", "appsec", "infosec", "cyber", "secops", "soc ")):
        return "security"
    if any(k in low for k in ("devops", "sre", "cloud", "infrastructure", "kubernetes", "platform engineer")):
        return "devops"
    if any(k in low for k in ("data", "analytics", "analyst", "ml ", "machine learning", "ai engineer", "scientist", "bi ")):
        return "data"
    if any(k in low for k in ("qa", "sdet", "test", "quality assurance")):
        return "qa"
    if any(k in low for k in ("frontend", "front-end", "react", "angular", "vue", "ui engineer", "ui developer", "web developer")):
        return "frontend"
    if any(k in low for k in ("member of technical staff", "mts", "smts", "engineer", "developer", "software", "backend", "full stack", "fullstack", "sde", "java", "python", "node")):
        return "backend"
    return "general"


def _build_india_market_benchmark(
    company: Company,
    role_title: str | None,
    exp_years: int | None,
) -> CompanyInsightBenchmarkOut:
    """Compute a realistic, clearly-labeled India market CTC & interview benchmark (₹0, no fake reviews)."""
    eff_role = (role_title or "").strip() or "Role"
    role_key = _classify_benchmark_role(eff_role)
    cat_label, base_lo, base_hi, diff, raw_rounds, tips = _ROLE_CTC_BASELINES[role_key]

    # Realistic India experience multipliers
    if exp_years is None:
        exp_mult, exp_band = 1.0, "2–5 yrs (typical)"
    elif exp_years <= 1:
        exp_mult, exp_band = 0.65, "0–2 yrs"
    elif exp_years <= 4:
        exp_mult, exp_band = 1.0, "2–5 yrs"
    elif exp_years <= 7:
        exp_mult, exp_band = 1.55, "5–8 yrs"
    else:
        exp_mult, exp_band = 2.15, "8+ yrs"

    tier_key, tier_mult, base_ratio, tier_label = _classify_company_comp_tier(company)
    if tier_key == "faang_tier1" and role_key in ("backend", "data", "devops", "security", "product", "frontend"):
        diff = "Hard"

    total_lo = round(base_lo * exp_mult * tier_mult, 1)
    total_hi = round(base_hi * exp_mult * tier_mult, 1)
    # Fixed base varies by comp structure (Big Tech mixes RSUs + bonus; MNC/services skew heavier base)
    fixed_lo = round(total_lo * base_ratio, 1)
    fixed_hi = round(total_hi * min(0.92, base_ratio + 0.08), 1)

    return CompanyInsightBenchmarkOut(
        is_estimate=True,
        source_label="Estimated India Market Benchmark (Not Employee-Verified)",
        role_title=eff_role,
        role_category=cat_label,
        experience_band=exp_band,
        company_tier_label=tier_label,
        min_base_ctc_lpa=fixed_lo,
        max_base_ctc_lpa=fixed_hi,
        min_total_ctc_lpa=total_lo,
        max_total_ctc_lpa=total_hi,
        typical_difficulty=diff,
        typical_rounds=[InterviewRoundItem(round=r, topics=t) for r, t in raw_rounds],
        prep_tips=tips,
        disclaimer=(
            f"Estimated India market range for {cat_label} ({exp_band}) at a {tier_label} company. "
            "This is NOT an employee-verified submission — share your real experience to help future candidates."
        ),
    )


class HelpfulToggleResponse(BaseModel):
    insight_id: int
    helpful_count: int
    upvoted_by_me: bool


def _to_insight_out(
    insight: CompanyInsight,
    *,
    company_name: str,
    upvoted_by_me: bool,
) -> CompanyInsightOut:
    raw_rounds = insight.rounds_summary if isinstance(insight.rounds_summary, list) else []
    rounds_items = [
        InterviewRoundItem(
            round=str(r.get("round") or "Interview"),
            topics=str(r.get("topics") or ""),
        )
        for r in raw_rounds
        if isinstance(r, dict) and (r.get("round") or r.get("topics"))
    ]
    return CompanyInsightOut(
        id=insight.id,
        company_id=insight.company_id,
        company_name=company_name,
        contributor_badge=insight.contributor_badge,
        role_title=insight.role_title,
        experience_years=int(insight.experience_years or 0),
        experience_label=f"{int(insight.experience_years or 0)}+ yrs",
        location=insight.location,
        interview_outcome=insight.interview_outcome,
        difficulty=insight.difficulty,
        rounds_summary=rounds_items,
        interview_tips=insight.interview_tips or "",
        base_ctc_lpa=float(insight.base_ctc_lpa) if insight.base_ctc_lpa is not None else None,
        total_ctc_lpa=float(insight.total_ctc_lpa) if insight.total_ctc_lpa is not None else None,
        helpful_count=int(insight.helpful_count or 0),
        upvoted_by_me=upvoted_by_me,
        created_at=format_relative_age(insight.created_at),
        created_at_iso=insight.created_at,
    )


def _compute_summary(
    company: Company,
    all_approved: list[CompanyInsight],
) -> CompanyInsightsSummaryOut:
    bases = [float(x.base_ctc_lpa) for x in all_approved if x.base_ctc_lpa is not None]
    totals = [float(x.total_ctc_lpa) for x in all_approved if x.total_ctc_lpa is not None]

    diff_scores = {"Easy": 1.0, "Medium": 2.0, "Hard": 3.0}
    scores = [diff_scores[x.difficulty] for x in all_approved if x.difficulty in diff_scores]
    avg_diff: str | None = None
    if scores:
        mean_val = sum(scores) / len(scores)
        if mean_val < 1.5:
            avg_diff = "Easy"
        elif mean_val <= 2.35:
            avg_diff = "Medium"
        else:
            avg_diff = "Hard"

    tag_counter: Counter[str] = Counter()
    for ins in all_approved:
        if not isinstance(ins.rounds_summary, list):
            continue
        for rnd in ins.rounds_summary:
            if isinstance(rnd, dict) and rnd.get("round"):
                tag_counter[normalize_round_tag(str(rnd["round"]))] += 1

    return CompanyInsightsSummaryOut(
        company_id=company.id,
        company_name=company.name,
        total_entries=len(all_approved),
        min_base_ctc_lpa=round(min(bases), 2) if bases else None,
        max_base_ctc_lpa=round(max(bases), 2) if bases else None,
        min_total_ctc_lpa=round(min(totals), 2) if totals else None,
        median_total_ctc_lpa=round(statistics.median(totals), 2) if totals else None,
        max_total_ctc_lpa=round(max(totals), 2) if totals else None,
        avg_difficulty=avg_diff,
        common_rounds=[tag for tag, _ in tag_counter.most_common(6)],
    )


@router.get("/companies/{company_id}/insights", response_model=CompanyInsightsListResponse)
async def list_company_insights(
    company_id: UUID,
    role: str | None = Query(default=None, max_length=120),
    role_title: str | None = Query(default=None, max_length=160),
    exp_years: int | None = Query(default=None, ge=0, le=30),
    min_exp: int | None = Query(default=None, ge=0, le=30),
    sort: Literal["recent", "helpful"] = Query(default="recent"),
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> CompanyInsightsListResponse:
    """List anonymized interview experiences & CTC benchmarks for a company."""
    company = (
        await db.execute(select(Company).where(Company.id == company_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    all_rows = list(
        (
            await db.execute(
                select(CompanyInsight)
                .where(
                    CompanyInsight.company_id == company_id,
                    CompanyInsight.is_approved.is_(True),
                )
                .order_by(CompanyInsight.created_at.desc())
            )
        )
        .scalars()
        .all()
    )

    summary = _compute_summary(company, all_rows)

    filtered = all_rows
    if role and role.strip():
        q_role = role.strip().lower()
        filtered = [row for row in filtered if q_role in (row.role_title or "").lower()]
    if min_exp is not None:
        filtered = [row for row in filtered if int(row.experience_years or 0) >= min_exp]

    if sort == "helpful":
        filtered = sorted(
            filtered,
            key=lambda r: (int(r.helpful_count or 0), r.created_at),
            reverse=True,
        )

    upvoted_ids: set[int] = set()
    if current_user is not None and filtered:
        ins_ids = [r.id for r in filtered]
        up_rows = (
            await db.execute(
                select(CompanyInsightUpvote.insight_id).where(
                    CompanyInsightUpvote.user_id == current_user.id,
                    CompanyInsightUpvote.insight_id.in_(ins_ids),
                )
            )
        ).scalars()
        upvoted_ids = set(up_rows)

    benchmark: CompanyInsightBenchmarkOut | None = None
    if len(filtered) == 0:
        benchmark = _build_india_market_benchmark(
            company,
            role_title=(role.strip() if role and role.strip() else role_title),
            exp_years=(min_exp if min_exp is not None else exp_years),
        )

    return CompanyInsightsListResponse(
        summary=summary,
        items=[
            _to_insight_out(
                row,
                company_name=company.name,
                upvoted_by_me=(row.id in upvoted_ids),
            )
            for row in filtered
        ],
        benchmark=benchmark,
    )


@router.post(
    "/companies/{company_id}/insights",
    response_model=CompanyInsightOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_company_insight(
    company_id: UUID,
    payload: CompanyInsightCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CompanyInsightOut:
    """Submit an anonymized interview experience & CTC benchmark for a company."""
    company = (
        await db.execute(select(Company).where(Company.id == company_id))
    ).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    existing_count = int(
        (
            await db.execute(
                select(func.count(CompanyInsight.id)).where(
                    CompanyInsight.company_id == company_id,
                    CompanyInsight.author_user_id == current_user.id,
                )
            )
        ).scalar_one()
        or 0
    )
    if existing_count >= 2:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit reached: you can submit up to 2 insights per company.",
        )

    badge = await compute_contributor_badge(db, user=current_user, company=company)
    rounds_payload = [
        {"round": r.round, "topics": r.topics}
        for r in payload.rounds_summary
        if r.round or r.topics
    ]

    insight = CompanyInsight(
        company_id=company.id,
        author_user_id=current_user.id,
        contributor_badge=badge,
        role_title=payload.role_title,
        experience_years=int(payload.experience_years),
        location=payload.location,
        interview_outcome=payload.interview_outcome,
        difficulty=payload.difficulty,
        rounds_summary=rounds_payload,
        interview_tips=payload.interview_tips,
        base_ctc_lpa=(
            Decimal(str(round(payload.base_ctc_lpa, 2)))
            if payload.base_ctc_lpa is not None
            else None
        ),
        total_ctc_lpa=(
            Decimal(str(round(payload.total_ctc_lpa, 2)))
            if payload.total_ctc_lpa is not None
            else None
        ),
        is_approved=True,
        helpful_count=0,
    )
    db.add(insight)
    await db.commit()
    await db.refresh(insight)

    return _to_insight_out(
        insight,
        company_name=company.name,
        upvoted_by_me=False,
    )


@router.post("/insights/{insight_id}/helpful", response_model=HelpfulToggleResponse)
async def toggle_insight_helpful(
    insight_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> HelpfulToggleResponse:
    """Toggle helpful upvote on an anonymous insight without duplicate inflation."""
    insight = (
        await db.execute(
            select(CompanyInsight).where(
                CompanyInsight.id == insight_id,
                CompanyInsight.is_approved.is_(True),
            )
        )
    ).scalar_one_or_none()
    if insight is None:
        raise HTTPException(status_code=404, detail="Insight not found")

    existing_vote = (
        await db.execute(
            select(CompanyInsightUpvote).where(
                CompanyInsightUpvote.user_id == current_user.id,
                CompanyInsightUpvote.insight_id == insight_id,
            )
        )
    ).scalar_one_or_none()

    if existing_vote is not None:
        await db.delete(existing_vote)
        insight.helpful_count = max(0, int(insight.helpful_count or 0) - 1)
        upvoted = False
    else:
        db.add(CompanyInsightUpvote(user_id=current_user.id, insight_id=insight_id))
        insight.helpful_count = int(insight.helpful_count or 0) + 1
        upvoted = True

    await db.commit()
    await db.refresh(insight)

    return HelpfulToggleResponse(
        insight_id=insight.id,
        helpful_count=int(insight.helpful_count or 0),
        upvoted_by_me=upvoted,
    )


@router.get("/admin/insights", response_model=list[CompanyInsightOut])
async def admin_list_recent_insights(
    limit: int = Query(default=50, ge=1, le=200),
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[CompanyInsightOut]:
    """Admin moderation queue of recent company interview & CTC insights."""
    rows = (
        await db.execute(
            select(CompanyInsight, Company.name)
            .join(Company, CompanyInsight.company_id == Company.id)
            .order_by(CompanyInsight.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        _to_insight_out(ins, company_name=cname, upvoted_by_me=False)
        for ins, cname in rows
    ]


@router.delete("/admin/insights/{insight_id}")
async def admin_delete_insight(
    insight_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str | int]:
    """Allow an admin to permanently delete spam or low-quality company insights."""
    insight = (
        await db.execute(select(CompanyInsight).where(CompanyInsight.id == insight_id))
    ).scalar_one_or_none()
    if insight is None:
        raise HTTPException(status_code=404, detail="Insight not found")

    await db.delete(insight)
    await db.commit()
    return {"deleted_id": insight_id, "status": "deleted"}
