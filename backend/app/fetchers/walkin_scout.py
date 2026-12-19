"""High-Volume Multi-Source Walk-in Interview Crawler & Batch AI/Regex Extractor."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.config.companies_registry import COMPANIES_BY_NAME, load_companies_registry
from app.core.config import get_settings
from app.core.timezone import IST_ZONE as IST_TZ
from app.db.models import Company, Job
from app.db.session import AsyncSessionLocal
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.india_public_feeds import IndiaPublicFeedsAggregator
from app.fetchers.utils import DEFAULT_HEADERS, INDIA_CITY_ALIASES, request_with_retry, strip_html
from app.fetchers.walkin_parser import (
    DEFAULT_WALKIN_DOCUMENTS,
    WALKIN_CATEGORIES,
    classify_walkin_category,
    extract_explicit_dates_from_text,
    extract_walkin_details,
    parse_walkin_date_value,
)
from app.schemas.job import RawJobPosting
from app.services.job_ingestion_service import ensure_company, normalize_and_upsert_job

logger = logging.getLogger(__name__)
settings = get_settings()

DEFAULT_TIME_SLOT = "10:00 AM - 3:00 PM IST"
FALLBACK_PHYSICAL_VENUE = "Company Office / Walk-in Venue (See Post Details)"
CRAWL_CONCURRENCY = 15

WALKIN_HUB_CITIES: tuple[str, ...] = (
    "Bengaluru",
    "Hyderabad",
    "Pune",
    "Chennai",
    "Gurugram",
    "Noida",
    "Delhi",
    "Mumbai",
    "Kolkata",
    "Ahmedabad",
    "Kochi",
    "Coimbatore",
    "Jaipur",
    "Indore",
    "Chandigarh",
)

WALKIN_CITY_URL_SLUGS: tuple[tuple[str, str], ...] = (
    ("bangalore", "Bengaluru"),
    ("hyderabad", "Hyderabad"),
    ("pune", "Pune"),
    ("chennai", "Chennai"),
    ("gurgaon", "Gurugram"),
    ("noida", "Noida"),
    ("delhi", "Delhi"),
    ("mumbai", "Mumbai"),
    ("kolkata", "Kolkata"),
    ("ahmedabad", "Ahmedabad"),
    ("kochi", "Kochi"),
    ("coimbatore", "Coimbatore"),
    ("jaipur", "Jaipur"),
    ("indore", "Indore"),
    ("chandigarh", "Chandigarh"),
)

WALKIN_DOMAIN_TRACKS: tuple[str, ...] = (
    "Software IT",
    "QA Testing",
    "Data Analytics",
    "Cloud Support",
    "BPO Operations",
    "Finance HR",
)

_BROWSER_USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
)

_LOCAL_CITY_ALIASES: dict[str, str] = {
    **INDIA_CITY_ALIASES,
    "cochin": "Kochi",
    "kochi": "Kochi",
    "ernakulam": "Kochi",
    "coimbatore": "Coimbatore",
    "trivandrum": "Thiruvananthapuram",
    "thiruvananthapuram": "Thiruvananthapuram",
    "vizag": "Visakhapatnam",
    "visakhapatnam": "Visakhapatnam",
    "baroda": "Vadodara",
    "vadodara": "Vadodara",
    "hosur": "Hosur",
    "manesar": "Gurugram",
    "thane": "Thane",
    "navi mumbai": "Navi Mumbai",
    "faridabad": "Faridabad",
    "ghaziabad": "Ghaziabad",
    "mohali": "Mohali",
    "chandigarh": "Chandigarh",
    "jaipur": "Jaipur",
    "indore": "Indore",
    "surat": "Surat",
    "nagpur": "Nagpur",
    "bhubaneswar": "Bhubaneswar",
    "mysuru": "Mysuru",
    "mysore": "Mysuru",
    "lucknow": "Lucknow",
    "bhopal": "Bhopal",
    "mangaluru": "Mangaluru",
    "mangalore": "Mangaluru",
    "nashik": "Nashik",
    "guwahati": "Guwahati",
}

VALID_INDIA_WALKIN_CITIES: set[str] = {
    "Bengaluru",
    "Hyderabad",
    "Pune",
    "Chennai",
    "Gurugram",
    "Noida",
    "Delhi",
    "New Delhi",
    "Mumbai",
    "Kolkata",
    "Ahmedabad",
    "Kochi",
    "Coimbatore",
    "Thiruvananthapuram",
    "Chandigarh",
    "Jaipur",
    "Indore",
    "Mysuru",
    "Bhubaneswar",
    "Nagpur",
    "Vadodara",
    "Surat",
    "Visakhapatnam",
    "Thane",
    "Navi Mumbai",
    "Mohali",
    "Faridabad",
    "Ghaziabad",
    "Hosur",
    "Lucknow",
    "Bhopal",
    "Mangaluru",
    "Nashik",
    "Guwahati",
}

_WEEKDAY_MAP = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "yahoo.com",
    "outlook.com",
    "hotmail.com",
    "proton.me",
    "icloud.com",
}

_GENERIC_PUBLISHERS = {
    "linkedin",
    "google",
    "shine",
    "shine.com",
    "timesjobs",
    "timesjobs.com",
    "freshersworld",
    "freshersworld.com",
    "naukri",
    "naukri.com",
    "indeed",
    "freejobalert",
    "freejobalert.com",
    "bing",
    "glassdoor",
    "ambitionbox",
    "apna",
    "workindia",
    "foundit",
    "monster",
    "youtube",
    "facebook",
    "instagram",
    "adda247",
    "testbook",
    "oliveboard",
    "shiksha",
    "careers360",
    "jagran josh",
    "jagranjosh",
    "sarkari result",
    "times of india",
    "hindustan times",
    "the hindu",
}

_BLOCKED_JUNK_DOMAINS = {
    "merriam-webster.com",
    "dictionary.com",
    "cambridge.org",
    "oxfordlearnersdictionaries.com",
    "wikipedia.org",
    "hotstar.com",
    "xda-developers.com",
    "bbs.pku.edu.cn",
    "quora.com",
    "reddit.com",
    "youtube.com",
    "instagram.com",
    "facebook.com",
    "zhihu.com",
    "baidu.com",
}


def is_blocked_walkin_url(url: str | None) -> bool:
    """Return True if URL belongs to a non-job dictionary, forum, or entertainment spam domain."""
    if not url:
        return False
    host = urlparse(url.strip()).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return any(host == d or host.endswith(f".{d}") for d in _BLOCKED_JUNK_DOMAINS)


def sanitize_walkin_urls(
    raw_url: str | None,
    *,
    company_name: str,
    title: str,
    city: str | None,
    career_portal_url: str | None = None,
    raw_text: str | None = None,
) -> tuple[str, str | None]:
    """Never expose news.google.com/google.com redirect links that trigger Google 'sorry' blocks."""
    cleaned = (raw_url or "").strip()
    host = urlparse(cleaned).netloc.lower() if cleaned else ""
    is_google_redirect = (
        "news.google.com" in host
        or ("google.com" in host and "/url" in cleaned)
        or is_blocked_walkin_url(cleaned)
    )

    clean_comp = re.sub(r"^Hiring Employer\s*\([^)]*\)$", "", company_name).strip()
    search_terms = " ".join(p for p in (clean_comp, title[:80], "walk-in", city or "India") if p).strip()
    li_jobs_url = f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(search_terms)}"
    li_posts_url = f"https://www.linkedin.com/search/results/content/?keywords={quote_plus(search_terms)}"

    if not cleaned or is_google_redirect:
        portal = (career_portal_url or "").strip()
        if portal and "google.com" not in urlparse(portal).netloc.lower():
            final_apply = portal
        else:
            final_apply = li_jobs_url
        has_li_hint = "linkedin" in (raw_text or "").lower() or "news.google.com" in host
        return final_apply, (li_posts_url if has_li_hint else None)

    return cleaned, cleaned


_NON_CORP_SPAM_RE = re.compile(
    r"\b(?:pre[\s-]?primary\s+teacher|nursery\s+teacher|kindergarten\s+teacher|primary\s+school\s+teacher|guest\s+faculty|teaching\s+posts|assistant\s+professor|school\s+teacher|gym\s+trainer|salaried\s+general\s+practitioner|meaning\s+of\s+walk)\b",
    re.IGNORECASE,
)

_RECAP_RE = re.compile(
    r"\b(?:successfully\s+conducted|thanks\s+to\s+everyone\s+who|was\s+a\s+huge\s+success|wrapped\s+up\s+our\s+walk[\s-]?in|glimpses?\s+from\s+our\s+walk[\s-]?in)\b",
    re.IGNORECASE,
)

_STRICT_WALKIN_INTENT_RE = re.compile(
    r"\b(?:walk[\s-]?in|walkin|hiring\s+drive|mega\s+drive|weekend\s+drive|recruitment\s+drive|face[\s-]?to[\s-]?face\s+interview|in[\s-]?person\s+interview)\b",
    re.IGNORECASE,
)

_VIRTUAL_ROLE_RE = re.compile(
    r"\b(?:work\s+from\s+home|wfh|virtual\s+(?:drive|interview|hiring)|online\s+interview(?:\s+only)?|remote\s+(?:only|position|role|job)|100%\s+remote)\b",
    re.IGNORECASE,
)

_INVALID_VENUE_VALUE_RE = re.compile(
    r"\b(?:remote|work\s+from\s+home|wfh|online\s+interview(?:\s+only)?|virtual\s+(?:drive|interview)|tbd|to\s+be\s+decided|not\s+specified|anywhere|experience\s*:|job\s+type\s*:|salary\s*:|ctc\s*:|apply\s+now)\b|india\s+office,\s*",
    re.IGNORECASE,
)

_VENUE_LINE_RE = re.compile(
    r"(?:(?:📍|🏢)\s*(?:(?:venue|location|address|walk[\s-]?in\s+(?:venue|location|address)|interview\s+(?:venue|location|address))\s*[:\-]?\s*)?|(?:venue|address|walk[\s-]?in\s+(?:venue|location|address)|interview\s+(?:venue|location|address)|location|facility|place)\s*[:\-]\s*)([^\n💼🕒🕙⏰📅💰📞]{8,280})",
    re.IGNORECASE,
)

_PHYSICAL_LANDMARK_RE = re.compile(
    r"\b(?:tech\s+park|business\s+park|it\s+park|tower|floor|road|rd\.?|street|st\.?|sector|phase|block|building|plot|campus|plaza|cyber|sez|main\s+rd|avenue|nagar|circle|layout|complex|park|facility|industrial\s+area|infopark|technopark|ecospace|ecoworld|manyata|embassy|bagmane|mindspace|cyber\s*towers|hitec\s*city|hitecity|whitefield|koramangala|indiranagar|marathahalli|electronic\s*city|bellandur|madhapur|gachibowli|kondapur|banjara\s*hills|magarpatta|hinjewadi|kharadi|baner|viman\s*nagar|yerwada|guindy|tidel|omr|sholinganallur|ambattur|ekkatuthangal|siruseri|dlf\s+cyber|udyog\s+vihar|sector\s+\d+|salt\s+lake|new\s+town|rajarhat|andheri|powai|lower\s+parel|bkc|malad|goregaon|vikhroli|kakkanad|saravanampatti|tidco)\b",
    re.IGNORECASE,
)

_ROLLING_DATE_RE = re.compile(
    r"\b(?:mon(?:day)?\s*(?:-|–|to)\s*fri(?:day)?|mon(?:day)?\s*(?:-|–|to)\s*sat(?:urday)?|all\s+weekdays|every\s+weekday|weekdays\s+only|this\s+week|immediate\s+walk[\s-]?in|walk[\s-]?in\s+going\s+on|ongoing\s+walk[\s-]?in|daily\s+walk[\s-]?in)\b",
    re.IGNORECASE,
)

_AMBIGUOUS_SINGLE_WORD_SLUGS = {
    "block",
    "target",
    "visa",
    "slice",
    "digit",
    "jupiter",
    "fi",
    "navi",
}


class ParsedWalkinDrive(BaseModel):
    """Structured Walk-in Interview record returned by AI or deterministic parser."""

    company_name: str
    title: str
    category: str = "Software & IT"
    min_experience_years: int = 0
    max_experience_years: int | None = None
    experience_label: str | None = None
    walkin_date: date | None = None
    walkin_time_slot: str = DEFAULT_TIME_SLOT
    walkin_venue: str = ""
    walkin_city: str
    walkin_poc_details: str | None = None
    walkin_documents_required: list[str] = Field(
        default_factory=lambda: list(DEFAULT_WALKIN_DOCUMENTS)
    )
    source_url: str | None = None


class _AIWalkinSchema(BaseModel):
    company_name: str
    title: str
    category: str = "Software & IT"
    min_experience_years: int = 0
    max_experience_years: int | None = None
    walkin_date_iso: str | None = Field(
        default=None,
        description="Upcoming date in YYYY-MM-DD format resolved against today's IST date.",
    )
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None
    walkin_poc_details: str | None = None
    walkin_documents_required: list[str] = Field(default_factory=list)


class _AIBatchItemSchema(_AIWalkinSchema):
    item_index: int


class _AIBatchResponseSchema(BaseModel):
    items: list[_AIBatchItemSchema] = Field(default_factory=list)


def _polite_headers() -> dict[str, str]:
    return {
        **DEFAULT_HEADERS,
        "User-Agent": random.choice(_BROWSER_USER_AGENTS),
    }


def today_ist_date() -> date:
    return datetime.now(IST_TZ).date()


def next_business_day_ist(start: date | None = None) -> date:
    cur = start or today_ist_date()
    while cur.weekday() >= 5:
        cur += timedelta(days=1)
    return cur


_LABELED_DATE_LINE_RE = re.compile(
    r"(?:📅|🗓️?|\b(?:walk[\s-]?in|drive|interview)?\s*date)\s*[:\-]\s*([^\n]+)",
    re.IGNORECASE,
)

_BAD_COMPANY_PREFIXES: tuple[str, ...] = (
    "hiring employer",
    "india tech employer",
    "confidential",
    "unknown",
    "undisclosed",
    "walk-in",
    "walk in",
    "walkin",
    "linkedin",
    "naukri",
    "indeed",
    "glassdoor",
    "shine",
    "timesjobs",
    "freshersworld",
    "foundit",
    "apna",
    "workindia",
    "reputed ",
    "leading ",
)

_TITLE_GARBAGE_LABEL_RE = re.compile(
    r"\b(?:Experience|Interview\s+Venue|Job\s+Code|Timing?s|Salary|CTC|Location|Venue|Address|Shift|Date)\s*:",
    re.IGNORECASE,
)

_ROLE_PREFIX_COMPANY_RE = re.compile(
    r"^(?:frontend|backend|full\s*stack|software|java|python|qa|sdet|senior|junior|lead)\s+(?:developer|engineer|architect|analyst)\s+",
    re.IGNORECASE,
)


def _parse_post_timestamp(raw_ts: datetime | str | None) -> datetime | None:
    if raw_ts is None:
        return None
    if isinstance(raw_ts, datetime):
        return raw_ts.astimezone(IST_TZ) if raw_ts.tzinfo else raw_ts.replace(tzinfo=timezone.utc).astimezone(IST_TZ)
    s = str(raw_ts).strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(IST_TZ) if dt.tzinfo else dt.replace(tzinfo=timezone.utc).astimezone(IST_TZ)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(IST_TZ) if dt.tzinfo else dt.replace(tzinfo=timezone.utc).astimezone(IST_TZ)
    except (TypeError, ValueError):
        return None


def _is_within_48h(post_published_at: datetime | str | None, reference_date: date | None = None) -> bool:
    pub_dt = _parse_post_timestamp(post_published_at)
    if pub_dt is None:
        return False
    now_ist = (
        datetime.combine(reference_date, datetime.now(IST_TZ).time(), tzinfo=IST_TZ)
        if reference_date is not None
        else datetime.now(IST_TZ)
    )
    delta = now_ist - pub_dt
    return timedelta(hours=-12) <= delta <= timedelta(hours=48)


def extract_cities_from_venue(venue_text: str | None) -> list[str]:
    """Extract canonical Indian city names appearing inside a venue/location string."""
    if not venue_text or not venue_text.strip():
        return []
    low = venue_text.lower()
    hits: list[tuple[int, str]] = []
    for alias, canonical in _LOCAL_CITY_ALIASES.items():
        m = re.search(rf"\b{re.escape(alias)}\b", low)
        if m:
            hits.append((m.start(), canonical))
    hits.sort(key=lambda pair: pair[0])
    ordered: list[str] = []
    seen: set[str] = set()
    for _, canonical in hits:
        if canonical not in seen:
            seen.add(canonical)
            ordered.append(canonical)
    return ordered


def is_valid_walkin_title(title: str | None) -> tuple[bool, str | None]:
    """Gate 2: Reject mid-word truncated snippets, raw field labels, and generic placeholders."""
    t = re.sub(r"\s+", " ", (title or "")).strip()
    if len(t) < 6 or len(t) > 110:
        return False, f"Walk-in title length must be between 6 and 110 chars (got {len(t)})."
    if re.match(r"^[a-z:,.;!?/\\\-]", t):
        return False, "Walk-in title starts with lowercase letter or stray punctuation (truncated snippet)."
    if t.endswith(("...", "…", "-")):
        return False, "Walk-in title ends mid-sentence with ellipsis or hyphen."
    if _TITLE_GARBAGE_LABEL_RE.search(t):
        return False, "Walk-in title contains raw field labels (Experience:/Interview Venue:/Date:/Job Code:)."
    low = t.lower()
    if (
        low.startswith("walk-in hiring drive (")
        or low.startswith("software / tech walk-in drive (")
        or "hiring employer" in low
    ):
        return False, "Walk-in title is a generic placeholder."
    return True, None


def is_valid_walkin_company(company_name: str | None) -> tuple[bool, str | None]:
    """Gate 3: Reject placeholder or publisher names as employer."""
    c = re.sub(r"\s+", " ", (company_name or "")).strip()
    if len(c) < 2 or len(c) > 90:
        return False, "Missing or oversized company name."
    low = c.lower()
    if any(low == pref.strip() or low.startswith(pref) for pref in _BAD_COMPANY_PREFIXES):
        return False, f"Placeholder or job-board company name rejected: '{c}'."
    if _ROLE_PREFIX_COMPANY_RE.match(c):
        return False, f"Role prefix concatenated into company name: '{c}'."
    if re.match(r"^[a-z:,.;!?/\\\-]", c):
        return False, f"Truncated company name rejected: '{c}'."
    return True, None


def extract_explicit_walkin_date(
    text: str,
    *,
    reference_date: date | None = None,
) -> date | None:
    found = extract_explicit_dates_from_text(text, reference_date=reference_date)
    return found[0] if found else None


def resolve_relative_walkin_date(
    text: str,
    explicit_date: str | date | None = None,
    *,
    allow_default_fallback: bool = False,
    reference_date: date | None = None,
    post_published_at: datetime | str | None = None,
    strict_explicit_date: bool = True,
) -> tuple[date | None, bool]:
    """Zero-fabrication IST walk-in date resolver. Returns `(date, explicitly_expired)`."""
    today = reference_date or today_ist_date()

    # 1. Labeled drive date line takes highest precedence so a past drive date is never masked.
    for m_lbl in _LABELED_DATE_LINE_RE.finditer(text):
        labeled_dates = extract_explicit_dates_from_text(m_lbl.group(1), reference_date=today)
        if labeled_dates:
            upcoming_lbl = [d for d in labeled_dates if d >= today]
            if upcoming_lbl:
                return upcoming_lbl[0], False
            return None, True

    # 2. Check ALL explicit calendar dates anywhere in text before any relative phrasing.
    found_dates = extract_explicit_dates_from_text(text, reference_date=today)
    if found_dates:
        upcoming_found = [d for d in found_dates if d >= today]
        if upcoming_found:
            return upcoming_found[0], False
        return None, True

    parsed = parse_walkin_date_value(explicit_date, reference_date=today)
    if parsed is not None:
        if parsed < today:
            return None, True
        return parsed, False

    # 3. Zero calendar dates: allow explicit "Tomorrow" / "This Saturday" ONLY with verified <=48h post timestamp
    #    (or when strict_explicit_date=False for explicit manual/interactive input).
    low = text.lower()
    verified_fresh_relative = (not strict_explicit_date) or _is_within_48h(post_published_at, reference_date=today)

    if re.search(r"\btomorrow\b", low) and verified_fresh_relative:
        return today + timedelta(days=1), False
    if re.search(r"\bthis\s+saturday\b", low) and verified_fresh_relative:
        days_ahead = (5 - today.weekday()) % 7
        return today + timedelta(days=days_ahead), False

    if not strict_explicit_date:
        if re.search(r"\btoday\b", low):
            return today, False
        if _ROLLING_DATE_RE.search(low):
            return next_business_day_ist(today), False
        if re.search(r"\b(?:this|coming|upcoming|next)\s+weekend\b", low):
            days_ahead = (5 - today.weekday()) % 7
            return today + timedelta(days=days_ahead or 7 if "next" in low else days_ahead), False
        m_day = re.search(
            r"\b(?:(this|coming|upcoming|next)\s+)?(monday|mon|tuesday|tue|wednesday|wed|thursday|thu|friday|fri|saturday|sat|sunday|sun)\b",
            low,
        )
        if m_day:
            modifier = (m_day.group(1) or "").strip()
            target_wd = _WEEKDAY_MAP[m_day.group(2)]
            days_ahead = (target_wd - today.weekday()) % 7
            if days_ahead == 0 and modifier in ("coming", "next"):
                days_ahead = 7
            return today + timedelta(days=days_ahead), False

    _ = allow_default_fallback
    return None, False


def is_virtual_or_remote_walkin(
    *,
    title: str,
    raw_text: str | None = None,
    walkin_venue: str | None = None,
) -> bool:
    """Strictly reject Remote / WFH / Virtual / Online Interview postings."""
    if _VIRTUAL_ROLE_RE.search(title) or _VIRTUAL_ROLE_RE.search(walkin_venue or ""):
        return True
    if re.search(r"\b(?:remote|work\s+from\s+home|wfh|online|virtual)\b", title, re.I):
        return True
    if raw_text and _VIRTUAL_ROLE_RE.search(raw_text):
        # Allow if the post explicitly says "In-person walk-in (not virtual)" — otherwise reject
        if not re.search(r"\bface[\s-]?to[\s-]?face\b", raw_text, re.I):
            return True
    return False


def is_valid_walkin_drive(
    *,
    title: str,
    raw_text: str | None,
    walkin_venue: str | None,
    walkin_city: str | None,
    walkin_date: date | None,
    company_name: str | None = None,
    reference_date: date | None = None,
) -> tuple[bool, list[str]]:
    """5 strict zero-fabrication physical walk-in rejection gates."""
    reasons: list[str] = []
    combined = f"{title}\n{raw_text or ''}"
    if not _STRICT_WALKIN_INTENT_RE.search(combined):
        reasons.append("Missing explicit walk-in or hiring-drive keywords in title/body.")

    if is_virtual_or_remote_walkin(title=title, raw_text=raw_text, walkin_venue=walkin_venue):
        reasons.append("Remote, Work from Home, or Virtual/Online interviews are not physical walk-ins.")

    title_ok, title_err = is_valid_walkin_title(title)
    if not title_ok and title_err:
        reasons.append(title_err)

    if company_name is not None:
        comp_ok, comp_err = is_valid_walkin_company(company_name)
        if not comp_ok and comp_err:
            reasons.append(comp_err)

    venue_clean = re.sub(r"\s+", " ", (walkin_venue or "")).strip(" ,;")
    venue_body = re.sub(r"^(?:location|venue|address)\s*[:\-]\s*", "", venue_clean, flags=re.I).strip()
    if (
        len(venue_body) < 10
        or venue_clean == FALLBACK_PHYSICAL_VENUE
        or venue_clean.endswith("-")
        or _INVALID_VENUE_VALUE_RE.search(venue_clean)
        or re.search(r"\b(?:is\s+hiring!|join\s+our\s+growing)\b", venue_clean, re.I)
    ):
        reasons.append(
            "Missing realistic concrete physical office/park venue (>=10 chars; placeholders & truncated addresses rejected)."
        )

    city_raw = (walkin_city or "").strip()
    canonical_city = _LOCAL_CITY_ALIASES.get(city_raw.lower(), city_raw)
    if canonical_city not in VALID_INDIA_WALKIN_CITIES:
        reasons.append(f"Invalid or non-India walk-in city '{city_raw}'.")
    else:
        venue_cities = extract_cities_from_venue(venue_clean)
        if not venue_cities:
            reasons.append("Walk-in venue must explicitly name a valid Indian city.")
        elif canonical_city not in venue_cities:
            reasons.append(
                f"Walk-in city '{canonical_city}' contradicts cities named in venue ({', '.join(venue_cities)})."
            )

    today = reference_date or today_ist_date()
    max_date = today + timedelta(days=45)
    if walkin_date is None or walkin_date < today or walkin_date > max_date:
        reasons.append("Walk-in drive date must be scheduled between today (IST) and +45 days.")

    return (len(reasons) == 0), reasons


def _infer_company_name(
    raw_text: str,
    *,
    source_name_hint: str | None = None,
    source_url: str | None = None,
    city_fallback: str | None = None,
) -> str:
    """Infer company name cleanly from registry matches, recruiter phrasing, HR email, or URL slug."""
    raw_text = unicodedata.normalize("NFKC", raw_text)
    low = raw_text.lower()
    for cfg in sorted(load_companies_registry(scope="all_india"), key=lambda c: -len(c.name)):
        if cfg.slug in ("linkedin", "remote"):
            continue
        if cfg.slug in _AMBIGUOUS_SINGLE_WORD_SLUGS:
            if re.search(
                rf"(?<![A-Za-z0-9\-])\b{re.escape(cfg.name)}\b(?:\s+Inc|\s+India|\s+Global|\s+is\s+hiring|\s+walk[\s-]?in)",
                raw_text,
            ):
                return cfg.name
            continue
        if len(cfg.name) >= 3 and re.search(rf"\b{re.escape(cfg.name.lower())}\b", low):
            return cfg.name

    # Match "<Name> Pvt. Ltd." / "<Name> India Private Limited" / "<Name> Technologies"
    m_ent = re.search(
        r"\b([A-Z][A-Za-z0-9&.\-]{1,25}(?:\s+[A-Z][A-Za-z0-9&.\-]{1,25}){0,4}\s+(?:India\s+)?(?:Pvt\.?\s*Ltd\.?|Private\s+Limited|Technologies|Solutions|Systems|Labs|Consulting|Services|Limited))\b",
        raw_text,
    )
    if m_ent:
        ent = re.sub(r"\s+", " ", m_ent.group(1)).strip(" .,-|")
        if 4 <= len(ent) <= 80 and not any(w in ent.lower() for w in ("walk-in", "walk in", "hiring drive")):
            return ent

    patterns = (
        re.compile(r"(?i:company|organization|employer)\s*[:\-]\s*([A-Z][A-Za-z0-9&.\- ]{2,55})"),
        re.compile(
            r"\b([A-Z][A-Za-z0-9&.\-]{2,30}(?:\s+[A-Z][A-Za-z0-9&.\-]{1,20}){0,2})\s+(?:is\s+(?:hiring|conducting)|conducting\s+a\s+walk[\s-]?in|invites?\s+applications)\b"
        ),
        re.compile(
            r"(?:walk[\s-]?in\s+(?:drive|interview)\s+(?:at|@|for)|hiring\s+at|join)\s+([A-Z][A-Za-z0-9&.\- ]{2,50})"
        ),
    )
    bad_company_words = {
        "we", "our", "india", "walk", "walk-in", "walkin", "urgent", "hiring", "mega", "drive",
        "interview", "openings", "multiple", "bengaluru", "bangalore", "hyderabad", "pune",
        "chennai", "gurugram", "gurgaon", "noida", "mumbai", "kolkata", "ahmedabad", "kochi",
        "coimbatore", "jaipur", "indore", "chandigarh", "weekend", "software", "gachibowli",
        "hitech city", "madhapur", "whitefield", "koramangala", "baner", "kharadi", "andheri",
        "velachery", "omr", "sector", "remote", "location", "not disclosed", "engineering",
        "recruitment", "jobs", "careers", "tech", "it", "hr", "sales", "developer",
    }
    city_prefix_re = re.compile(
        r"^(?:bengaluru|bangalore|hyderabad|pune|chennai|gurugram|gurgaon|noida|mumbai|kolkata|ahmedabad|kochi|coimbatore|jaipur|indore|chandigarh|india)\s+",
        re.IGNORECASE,
    )
    for pat in patterns:
        m = pat.search(raw_text)
        if m:
            candidate = re.sub(r"\s+", " ", m.group(1)).strip(" .,-|")
            candidate = city_prefix_re.sub("", candidate).strip()
            low_cand = candidate.lower()
            if (
                candidate
                and len(candidate) >= 3
                and not re.match(r"^\d+\s*(?:am|pm|hrs?|yrs?)$", low_cand)
                and low_cand not in bad_company_words
                and low_cand not in _GENERIC_PUBLISHERS
                and not any(
                    w in low_cand
                    for w in ("walk-in", "walk in", "hiring drive", "we're hiring", "are hiring", "team member", "monitoring")
                )
            ):
                return candidate[:100]

    first_line = raw_text.splitlines()[0] if raw_text else ""
    if "|" in first_line:
        for seg in first_line.split("|"):
            clean_seg = re.sub(r"[^\w\s&.\-]", " ", seg).strip(" .,-")
            clean_seg = re.sub(r"\s+", " ", clean_seg)
            clean_seg = city_prefix_re.sub("", clean_seg).strip()
            low_seg = clean_seg.lower()
            if (
                3 <= len(clean_seg) <= 45
                and low_seg not in bad_company_words
                and not any(
                    k in low_seg
                    for k in ("hiring", "walk-in", "walk in", "walkin", "drive", "opportunity", "location", "interview")
                )
            ):
                return clean_seg.title() if clean_seg.isupper() else clean_seg

    m_email = re.search(r"[a-zA-Z0-9._%+-]+@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", raw_text)
    if m_email:
        domain = m_email.group(1).lower()
        if domain not in _FREE_EMAIL_DOMAINS:
            brand = domain.split(".")[0]
            if len(brand) >= 2 and brand not in bad_company_words:
                return brand.capitalize()

    if source_name_hint:
        clean_src = source_name_hint.strip()
        if (
            clean_src
            and len(clean_src) >= 3
            and clean_src.lower() not in _GENERIC_PUBLISHERS
            and clean_src.lower() not in bad_company_words
        ):
            return clean_src[:100]

    if source_url and "shine.com/jobs/" in source_url:
        parts = [p for p in urlparse(source_url).path.split("/") if p]
        if len(parts) >= 3 and parts[0] == "jobs":
            slug_comp = parts[2].replace("-", " ").strip().title()
            if slug_comp and slug_comp.lower() not in bad_company_words and len(slug_comp) >= 2:
                return slug_comp[:100]

    return ""


def _infer_walkin_city(raw_text: str) -> str | None:
    low = raw_text.lower()
    for alias, canonical in _LOCAL_CITY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", low):
            return canonical
    return None


def _clean_extracted_title(raw_title: str) -> str:
    t = re.sub(r"[#*•|]+", " ", raw_title)
    t = re.split(
        r"\b(?:Date|Time|Timings|Shift|Venue|Location|Address|Experience|Exp|Job\s*Code|Interview\s*Venue|For\s*Queries)\s*[:\-]|(?:📍|📅|🕙|💼|📞)",
        t,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    return re.sub(r"\s+", " ", t).strip(" .,-:")


def _infer_title(raw_text: str, company_name: str) -> str:
    for pat in (
        re.compile(
            r"(?:role|position|job\s+title|hiring\s+for|openings?\s+for|invites\s+applications\s+for(?:\s+the\s+position\s+of)?)\s*[:\-]?\s*([^\n]{4,140})",
            re.I,
        ),
    ):
        m = pat.search(raw_text)
        if m:
            t = _clean_extracted_title(m.group(1))
            ok, _ = is_valid_walkin_title(t)
            if ok:
                return t[:110]

    for line in raw_text.splitlines():
        clean = _clean_extracted_title(re.sub(r"[^\w\s/+&().\-]", " ", line))
        ok, _ = is_valid_walkin_title(clean)
        if ok and any(
            kw in clean.lower()
            for kw in (
                "engineer", "developer", "analyst", "architect", "manager", "designer",
                "sdet", "qa", "devops", "scientist", "consultant", "executive", "associate",
                "support",
            )
        ):
            if company_name.lower() != clean.lower():
                return clean[:110]

    return ""


def _infer_venue(
    text: str,
    city: str | None = None,
    *,
    allow_office_fallback: bool = False,
) -> str:
    m_v = _VENUE_LINE_RE.search(text)
    if m_v:
        v = re.sub(r"\s+", " ", m_v.group(1)).strip(" ,;")
        if v and not _INVALID_VENUE_VALUE_RE.search(v) and not v.endswith("-") and len(v) >= 10:
            return v[:280]

    for line in text.splitlines():
        clean = re.sub(r"\s+", " ", line).strip(" ,;")
        if (
            10 <= len(clean) <= 280
            and not clean.endswith("-")
            and _PHYSICAL_LANDMARK_RE.search(clean)
            and not _INVALID_VENUE_VALUE_RE.search(clean)
            and extract_cities_from_venue(clean)
        ):
            return clean

    m_at = re.search(
        r"\b(?:at\s+(?:our\s+)?)([A-Z0-9][A-Za-z0-9&.,'/\- ]{4,90}?(?:facility|campus|office|tower|park|sector\s+\d+|phase\s+\d+|city|road|nagar|layout|koramangala|whitefield|indiranagar|marathahalli|madhapur|gachibowli|hitech\s*city|kondapur|baner|kharadi|magarpatta|hinjewadi|guindy|omr|sholinganallur|ekkatuthangal|powai|andheri|bkc|salt\s+lake|new\s+town)[^\n]{0,60})",
        text,
        re.IGNORECASE,
    )
    if m_at:
        cand = re.sub(r"\s+", " ", m_at.group(1)).strip(" ,;.")
        if len(cand) >= 10 and not _INVALID_VENUE_VALUE_RE.search(cand) and extract_cities_from_venue(cand):
            return cand[:280]

    _ = city, allow_office_fallback
    return ""


def _extract_poc_line(raw_text: str) -> str | None:
    m_email = re.search(r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", raw_text)
    m_phone = re.search(r"((?:\+91[\s-]?)?[6-9]\d{9}|0\d{2,4}[\s-]?\d{6,8})", raw_text)
    m_poc = re.search(
        r"(?:(?:📞|☎️)\s*(?:(?:for\s+queries|queries|contact(?:\s+person)?|hr|poc)\s*[:\-]?\s*)?|(?:poc|hr|contact(?:\s+person)?|coordinator|for\s+queries|queries|reach\s+out(?:\s+to)?)\s*[:\-]\s*)([^\n]{3,140})",
        raw_text,
        re.IGNORECASE,
    )
    parts: list[str] = []
    if m_poc:
        cleaned = re.sub(r"\s+", " ", m_poc.group(1)).strip(" ,;:")
        if "hidden_email" not in cleaned.lower():
            parts.append(cleaned)
    if m_phone and m_phone.group(1) not in " ".join(parts):
        parts.append(m_phone.group(1))
    if m_email and m_email.group(1) not in " ".join(parts):
        parts.append(m_email.group(1))
    return " | ".join(parts)[:250] if parts else None


def _extract_documents(raw_text: str) -> list[str]:
    docs: list[str] = []
    m_block = re.search(
        r"(?:documents?\s+(?:required|to\s+carry)|things?\s+to\s+carry|carry)\s*[:\-]?\s*([^\n]{5,240})",
        raw_text,
        re.IGNORECASE,
    )
    if m_block:
        for part in re.split(r"[,;/|•]+", m_block.group(1)):
            cleaned = part.strip(" .-")
            if 3 <= len(cleaned) <= 80:
                docs.append(cleaned)
    return docs[:8] if docs else list(DEFAULT_WALKIN_DOCUMENTS)


def _build_parsed_drive(
    *,
    text: str,
    source_post_url: str | None,
    ai_out: _AIWalkinSchema | None,
    allow_rolling_fallback: bool,
    allow_office_fallback: bool = False,
    company_hint: str | None = None,
    title_hint: str | None = None,
    city_hint: str | None = None,
    source_name_hint: str | None = None,
    reference_date: date | None = None,
    post_published_at: datetime | str | None = None,
    strict_explicit_date: bool = True,
) -> tuple[ParsedWalkinDrive, bool]:
    """Return `(ParsedWalkinDrive, explicitly_expired_date)` with strict zero-fabrication rules."""
    _ = city_hint, allow_office_fallback
    det_walkin = extract_walkin_details(
        title=title_hint or (text.splitlines()[0][:180] if text else "Walk-in Drive"),
        description=text,
        explicit_is_walkin=True,
    )

    # Extract physical venue first — NEVER fall back to placeholder or search query city.
    raw_ai_venue = ai_out.walkin_venue.strip() if ai_out and ai_out.walkin_venue else ""
    if raw_ai_venue and _INVALID_VENUE_VALUE_RE.search(raw_ai_venue):
        w_venue = raw_ai_venue
    else:
        extracted_venue = det_walkin.walkin_venue or _infer_venue(
            text, None, allow_office_fallback=False
        )
        w_venue = (
            (raw_ai_venue if raw_ai_venue and raw_ai_venue != FALLBACK_PHYSICAL_VENUE else "")
            or extracted_venue
        )

    # Gate 4: Derive walkin_city strictly from walkin_venue (never from search query city_hint).
    venue_cities = extract_cities_from_venue(w_venue)
    ai_city = _LOCAL_CITY_ALIASES.get(
        (ai_out.walkin_city or "").strip().lower(),
        (ai_out.walkin_city or "").strip(),
    ) if ai_out and ai_out.walkin_city else ""
    det_city = _LOCAL_CITY_ALIASES.get(
        (det_walkin.walkin_city or "").strip().lower(),
        (det_walkin.walkin_city or "").strip(),
    ) if det_walkin.walkin_city else ""

    if ai_city and ai_city in venue_cities:
        city = ai_city
    elif det_city and det_city in venue_cities:
        city = det_city
    elif venue_cities:
        city = venue_cities[0]
    else:
        city = ""

    raw_company_hint = (company_hint or "").strip()
    company_name = (
        (ai_out.company_name.strip() if ai_out and ai_out.company_name else "")
        or (raw_company_hint if is_valid_walkin_company(raw_company_hint)[0] else "")
        or _infer_company_name(
            text,
            source_name_hint=source_name_hint,
            source_url=source_post_url,
            city_fallback=None,
        )
    )
    if company_name.lower() in COMPANIES_BY_NAME:
        company_name = COMPANIES_BY_NAME[company_name.lower()].name

    cand_ai_title = ai_out.title.strip() if ai_out and ai_out.title else ""
    cand_hint_title = _clean_extracted_title(title_hint) if title_hint else ""
    if cand_ai_title and is_valid_walkin_title(cand_ai_title)[0]:
        title = cand_ai_title
    elif cand_hint_title and is_valid_walkin_title(cand_hint_title)[0]:
        title = cand_hint_title
    else:
        title = _infer_title(text, company_name)

    w_date, explicitly_expired = resolve_relative_walkin_date(
        text,
        explicit_date=ai_out.walkin_date_iso if ai_out else det_walkin.walkin_date,
        allow_default_fallback=allow_rolling_fallback,
        reference_date=reference_date,
        post_published_at=post_published_at,
        strict_explicit_date=strict_explicit_date,
    )
    w_slot = (
        det_walkin.walkin_time_slot
        or (ai_out.walkin_time_slot if ai_out and ai_out.walkin_time_slot else None)
        or DEFAULT_TIME_SLOT
    )

    w_poc = (
        (ai_out.walkin_poc_details if ai_out and ai_out.walkin_poc_details else None)
        or det_walkin.walkin_poc_details
        or _extract_poc_line(text)
    )
    w_docs = (
        [d.strip() for d in ai_out.walkin_documents_required if d and d.strip()]
        if ai_out and ai_out.walkin_documents_required
        else _extract_documents(text)
    )

    # Enforce single minimum experience (min = highest_min, max = None) via extract_experience_range
    exp_meta: dict[str, Any] = {}
    if ai_out is not None:
        exp_meta["min_experience_years"] = ai_out.min_experience_years
        if ai_out.max_experience_years is not None:
            exp_meta["max_experience_years"] = ai_out.max_experience_years
    parsed_exp = extract_experience_range(
        title=title,
        description=text,
        raw_metadata=exp_meta or None,
    )
    single_min_exp = int(parsed_exp.min_experience_years or 0)
    exp_label = f"{single_min_exp}+ yrs"

    category = classify_walkin_category(
        title,
        text,
        explicit_category=ai_out.category if ai_out else None,
    )

    return (
        ParsedWalkinDrive(
            company_name=company_name[:120],
            title=title[:300],
            category=category,
            min_experience_years=single_min_exp,
            max_experience_years=None,
            experience_label=exp_label,
            walkin_date=w_date,
            walkin_time_slot=w_slot[:120],
            walkin_venue=w_venue[:1000],
            walkin_city=city[:100],
            walkin_poc_details=w_poc[:255] if w_poc else None,
            walkin_documents_required=w_docs or list(DEFAULT_WALKIN_DOCUMENTS),
            source_url=(source_post_url or "").strip()[:500] or None,
        ),
        explicitly_expired,
    )


async def _gemini_extract_walkin(raw_post_text: str) -> _AIWalkinSchema | None:
    if not settings.gemini_api_key:
        return None
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return None

    ist_today = today_ist_date().isoformat()
    prompt = (
        f"Today's date in India (IST) is {ist_today}.\n"
        "Extract structured Walk-in Interview Drive metadata from this recruiter post or snippet.\n"
        "Rules:\n"
        f"1. category MUST be one of: {', '.join(WALKIN_CATEGORIES)}.\n"
        "2. Extract the exact date written in the post (converting '7th August 2026' to '2026-08-07'). Do NOT substitute today's or tomorrow's date if an explicit past date is written in the text. Only resolve explicit relative phrases ('this Saturday', 'tomorrow', 'this weekend', 'Mon-Fri', 'All Weekdays') into YYYY-MM-DD >= today when zero calendar dates appear.\n"
        "3. Extract min_experience_years strictly from required qualifications.\n"
        f"4. Standardize walkin_city among: {', '.join(WALKIN_HUB_CITIES)}.\n"
        "5. Extract the exact venue string after Location/Venue/Address/📍 and the exact time window after Time/Timings/🕙/🕒. If remote/work-from-home/virtual interview, set walkin_venue='Remote'.\n\n"
        f"POST TEXT:\n{raw_post_text[:4500]}\n"
    )

    def _call() -> _AIWalkinSchema | None:
        client = genai.Client(api_key=settings.gemini_api_key)
        resp = client.models.generate_content(
            model=settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_AIWalkinSchema,
                temperature=0.0,
            ),
        )
        if not resp.text:
            return None
        return _AIWalkinSchema.model_validate_json(resp.text)

    try:
        return await asyncio.to_thread(_call)
    except Exception as exc:
        logger.debug("Gemini single walkin parse skipped, falling back to regex: %s", exc)
        return None


async def extract_walkins_batch_with_gemini(
    raw_items: list[dict[str, Any]],
    *,
    allow_undated_fallback: bool = False,
    allow_office_fallback: bool = False,
    reference_date: date | None = None,
    strict_explicit_date: bool = True,
) -> list[tuple[ParsedWalkinDrive, bool]]:
    """Batch-extract 10-15 walk-in postings per Gemini call with deterministic regex fallback."""
    if not raw_items:
        return []

    ai_by_idx: dict[int, _AIWalkinSchema] = {}
    if settings.gemini_api_key:
        try:
            from google import genai
            from google.genai import types

            ist_today = today_ist_date().isoformat()
            packed = [
                {
                    "item_index": idx,
                    "url": item.get("url"),
                    "text": str(item.get("text") or "")[:1800],
                }
                for idx, item in enumerate(raw_items)
            ]
            prompt = (
                f"Today's date in India (IST) is {ist_today}.\n"
                "Extract structured India Walk-in Interview Drive metadata for each item in ITEMS.\n"
                f"Allowed categories: {', '.join(WALKIN_CATEGORIES)}.\n"
                f"Primary Indian cities: {', '.join(WALKIN_HUB_CITIES)}.\n"
                "Extract the exact date written in the post (converting '7th August 2026' to '2026-08-07'). Do NOT substitute today's or tomorrow's date if an explicit past date is written in the text. Only resolve explicit relative phrases ('Tomorrow', 'This Saturday', 'This Weekend', 'Mon-Fri', 'This Week') into YYYY-MM-DD >= today when zero calendar dates appear.\n"
                "Extract the exact venue string after Location/Venue/Address/📍 and exact time window after Time/🕙/🕒. If an item is Remote / Work from Home / Virtual interview, set walkin_venue='Remote'.\n\n"
                f"ITEMS:\n{json.dumps(packed, ensure_ascii=False)}"
            )

            def _call_batch() -> _AIBatchResponseSchema | None:
                client = genai.Client(api_key=settings.gemini_api_key)
                resp = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_AIBatchResponseSchema,
                        temperature=0.0,
                    ),
                )
                if not resp.text:
                    return None
                return _AIBatchResponseSchema.model_validate_json(resp.text)

            batch_res = await asyncio.to_thread(_call_batch)
            if batch_res:
                for entry in batch_res.items:
                    if 0 <= entry.item_index < len(raw_items):
                        ai_by_idx[entry.item_index] = entry
        except Exception as exc:
            logger.debug("Gemini batch walkin extraction skipped, using regex fallback: %s", exc)

    parsed_results: list[tuple[ParsedWalkinDrive, bool]] = []
    for idx, item in enumerate(raw_items):
        text = unicodedata.normalize("NFKC", str(item.get("text") or "").strip())
        # Allow rolling date fallback per item if it was flagged fresh from live crawler (default True for crawlers, False for strict manual paste)
        item_rolling = bool(item.get("allow_rolling_date", allow_undated_fallback))
        parsed_results.append(
            _build_parsed_drive(
                text=text,
                source_post_url=item.get("url"),
                ai_out=ai_by_idx.get(idx),
                allow_rolling_fallback=item_rolling,
                allow_office_fallback=allow_office_fallback,
                company_hint=item.get("company_hint"),
                title_hint=item.get("title_hint"),
                city_hint=item.get("city_hint"),
                source_name_hint=item.get("source_name_hint"),
                reference_date=reference_date,
                post_published_at=item.get("published_at"),
                strict_explicit_date=strict_explicit_date,
            )
        )
    return parsed_results


async def parse_walkin_post_with_ai(
    raw_post_text: str,
    source_post_url: str | None = None,
    *,
    allow_undated_fallback: bool = False,
    reference_date: date | None = None,
    post_published_at: datetime | str | None = None,
    strict_explicit_date: bool = True,
) -> ParsedWalkinDrive:
    """Parse raw recruiter/LinkedIn/WhatsApp walk-in text into structured drive metadata."""
    text = unicodedata.normalize("NFKC", (raw_post_text or "").strip())
    ai_out = await _gemini_extract_walkin(text)
    parsed, _expired = _build_parsed_drive(
        text=text,
        source_post_url=source_post_url,
        ai_out=ai_out,
        allow_rolling_fallback=allow_undated_fallback,
        allow_office_fallback=False,
        reference_date=reference_date,
        post_published_at=post_published_at,
        strict_explicit_date=strict_explicit_date,
    )
    return parsed


def split_bulk_walkin_posts(raw_bulk_text: str) -> list[str]:
    """Split 10-50 pasted LinkedIn or WhatsApp walk-in posts separated by '---' or blank lines."""
    normalized = unicodedata.normalize("NFKC", (raw_bulk_text or "").strip())
    if not normalized:
        return []
    # First split on explicit horizontal dividers (--- or ===)
    if re.search(r"(?m)^\s*(?:-{3,}|={3,}|\*{3,})\s*$", normalized):
        chunks = re.split(r"(?m)^\s*(?:-{3,}|={3,}|\*{3,})\s*$", normalized)
    else:
        # Split on double+ blank lines
        chunks = re.split(r"\n\s*\n", normalized)
    posts = [c.strip() for c in chunks if len(c.strip()) >= 20]
    return posts[:60]


class WalkinScoutService:
    """High-volume multi-source Walk-in Drive crawler & background orchestrator."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._status: dict[str, Any] = self._blank_status()

    @staticmethod
    def _blank_status() -> dict[str, Any]:
        return {
            "status": "idle",
            "phase": "idle",
            "queries_completed": 0,
            "total_queries": 0,
            "raw_candidates_fetched": 0,
            "fetched": 0,
            "raw_fetched": 0,
            "batches_processed": 0,
            "total_batches": 0,
            "parsed_walkins": 0,
            "new_inserted": 0,
            "updated": 0,
            "rejected_remote": 0,
            "rejected_no_city": 0,
            "rejected_expired": 0,
            "rejected_other": 0,
            "skipped_invalid": 0,
            "companies_auto_created": 0,
            "total_active_walkins": 0,
            "serper_configured": bool(settings.serper_api_key),
            "jsearch_configured": bool(settings.jsearch_api_key),
            "gemini_configured": bool(settings.gemini_api_key),
            "started_at": None,
            "finished_at": None,
            "elapsed_seconds": 0.0,
            "error": None,
        }

    def get_sync_status(self) -> dict[str, Any]:
        snapshot = dict(self._status)
        snapshot["serper_configured"] = bool(settings.serper_api_key)
        snapshot["jsearch_configured"] = bool(settings.jsearch_api_key)
        snapshot["gemini_configured"] = bool(settings.gemini_api_key)
        if snapshot["status"] == "running" and snapshot.get("_started_mono"):
            snapshot["elapsed_seconds"] = round(
                time.monotonic() - float(snapshot["_started_mono"]), 1
            )
        snapshot.pop("_started_mono", None)
        return snapshot

    def mark_sync_queued(self, total_queries: int = 0) -> dict[str, Any]:
        now_iso = datetime.now(timezone.utc).isoformat()
        self._status = {
            **self._blank_status(),
            "status": "running",
            "phase": "crawling",
            "total_queries": total_queries,
            "started_at": now_iso,
            "_started_mono": time.monotonic(),
        }
        return self.get_sync_status()

    @staticmethod
    def _is_walkin_text(text: str) -> bool:
        return bool(_STRICT_WALKIN_INTENT_RE.search(text))

    async def _fetch_jsearch_matrix(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        if not settings.jsearch_api_key:
            return []
        queries = [
            f"walk in interview {city}"
            for city in WALKIN_HUB_CITIES
        ] + [
            f"walk-in drive software QA data {city}"
            for city in WALKIN_HUB_CITIES[:8]
        ]

        async def _one(q: str, city_idx: int) -> list[dict[str, Any]]:
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        "https://jsearch.p.rapidapi.com/search",
                        max_retries=1,
                        timeout=httpx.Timeout(15.0, connect=5.0),
                        headers={
                            **_polite_headers(),
                            "X-RapidAPI-Key": settings.jsearch_api_key or "",
                            "X-RapidAPI-Host": "jsearch.p.rapidapi.com",
                        },
                        params={"query": q, "page": "1", "num_pages": "5", "date_posted": "week"},
                    )
                    out: list[dict[str, Any]] = []
                    for item in r.json().get("data") or []:
                        comp = str(item.get("employer_name") or "").strip()
                        title = str(item.get("job_title") or "").strip()
                        desc = strip_html(str(item.get("job_description") or ""))
                        city_hint = str(item.get("job_city") or "").strip() or None
                        if title and self._is_walkin_text(f"{title}\n{desc}"):
                            out.append(
                                {
                                    "text": f"Company: {comp or 'Employer'}\nRole: {title}\nCity: {city_hint or 'India'}\n{desc[:2600]}",
                                    "url": str(item.get("job_apply_link") or item.get("job_google_link") or "").strip() or None,
                                    "company_hint": comp or None,
                                    "title_hint": title,
                                    "city_hint": city_hint,
                                    "allow_rolling_date": True,
                                }
                            )
                    return out
                except Exception as exc:
                    logger.debug("JSearch walk-in query skipped (%s): %s", q, exc)
                    return []

        results = await asyncio.gather(
            *(_one(q, idx) for idx, q in enumerate(queries)),
            return_exceptions=True,
        )
        hits: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, list):
                hits.extend(res)
        return hits

    async def _fetch_adzuna_walkins(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        if not (settings.adzuna_app_id and settings.adzuna_app_key):
            return []
        terms = ("walk-in interview", "walkin drive", "weekend hiring drive", "mega drive")

        async def _one(what: str, page_num: int) -> list[dict[str, Any]]:
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        f"https://api.adzuna.com/v1/api/jobs/in/search/{page_num}",
                        max_retries=1,
                        timeout=httpx.Timeout(12.0, connect=5.0),
                        headers=_polite_headers(),
                        params={
                            "app_id": settings.adzuna_app_id,
                            "app_key": settings.adzuna_app_key,
                            "results_per_page": 50,
                            "max_days_old": 14,
                            "what": what,
                        },
                    )
                    out: list[dict[str, Any]] = []
                    for item in r.json().get("results") or []:
                        comp = str((item.get("company") or {}).get("display_name") or "").strip()
                        title = str(item.get("title") or "").strip()
                        desc = strip_html(str(item.get("description") or ""))
                        loc = str((item.get("location") or {}).get("display_name") or "India")
                        if title and self._is_walkin_text(f"{title}\n{desc}"):
                            out.append(
                                {
                                    "text": f"Company: {comp or 'India Employer'}\nRole: {title}\nCity: {loc}\n{desc[:2600]}",
                                    "url": str(item.get("redirect_url") or "").strip() or None,
                                    "company_hint": comp or None,
                                    "title_hint": title,
                                    "city_hint": loc,
                                    "allow_rolling_date": True,
                                }
                            )
                    return out
                except Exception:
                    return []

        tasks = [_one(w, p) for w in terms for p in (1, 2, 3)]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        hits: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, list):
                hits.extend(res)
        return hits

    async def _fetch_serper_or_cse_matrix(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        if not settings.serper_api_key and not (settings.google_cse_api_key and settings.google_cse_cx):
            return []

        queries: list[tuple[str, str | None]] = []
        for city in WALKIN_HUB_CITIES:
            queries.append((f'"walk in interview" {city}', city))
            queries.append((f'"walk-in drive" {city} venue OR address', city))
            queries.append((f'site:linkedin.com/posts "walk-in" {city}', city))
            queries.append((f'site:linkedin.com/jobs "walk-in" {city}', city))
        for city in WALKIN_HUB_CITIES[:8]:
            for track in ("Software Developer", "QA Testing", "Data Analyst"):
                queries.append((f'"walk-in" {track} {city}', city))

        async def _one(q: str, city_hint: str | None) -> list[dict[str, Any]]:
            async with sem:
                out: list[dict[str, Any]] = []
                try:
                    if settings.serper_api_key:
                        r = await request_with_retry(
                            client,
                            "POST",
                            "https://google.serper.dev/search",
                            max_retries=1,
                            timeout=httpx.Timeout(12.0, connect=5.0),
                            headers={
                                "X-API-KEY": settings.serper_api_key,
                                "Content-Type": "application/json",
                            },
                            json={"q": q, "gl": "in", "num": 20, "tbs": "qdr:w"},
                        )
                        items = r.json().get("organic") or []
                    else:
                        r = await request_with_retry(
                            client,
                            "GET",
                            "https://www.googleapis.com/customsearch/v1",
                            max_retries=1,
                            timeout=httpx.Timeout(12.0, connect=5.0),
                            params={
                                "key": settings.google_cse_api_key,
                                "cx": settings.google_cse_cx,
                                "q": q,
                                "num": 10,
                                "dateRestrict": "w2",
                            },
                        )
                        items = r.json().get("items") or []

                    for item in items:
                        title = str(item.get("title") or "")
                        snippet = str(item.get("snippet") or "")
                        link = str(item.get("link") or "").strip()
                        combined = f"{title}\n{snippet}"
                        if self._is_walkin_text(combined):
                            out.append(
                                {
                                    "text": combined,
                                    "url": link or None,
                                    "city_hint": city_hint,
                                    "allow_rolling_date": True,
                                }
                            )
                except Exception as exc:
                    logger.debug("Serper/CSE walk-in query skipped (%s): %s", q[:45], exc)
                return out

        results = await asyncio.gather(*(_one(q, ch) for q, ch in queries[:72]), return_exceptions=True)
        hits: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, list):
                hits.extend(res)
        return hits

    async def _fetch_freshersworld_walkins(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        """Multi-page Freshersworld crawler (pages 1-10 + 15 city walk-in feeds)."""
        list_urls: list[tuple[str, str | None]] = [
            (f"https://www.freshersworld.com/jobs/jobsearch/walk-in-jobs?&limit=20&offset={page_idx * 20}", None)
            for page_idx in range(10)
        ] + [
            (f"https://www.freshersworld.com/jobs/jobsearch/walk-in-jobs-in-{slug}", city)
            for slug, city in WALKIN_CITY_URL_SLUGS
        ]

        detail_targets: list[tuple[str, str | None, str | None, str | None]] = []
        seen_urls: set[str] = set()

        async def _list_page(url: str, city_hint: str | None) -> None:
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        url,
                        max_retries=1,
                        timeout=httpx.Timeout(12.0, connect=5.0),
                        headers=_polite_headers(),
                    )
                    soup = BeautifulSoup(r.text, "html.parser")
                    for card in soup.select(".job-container"):
                        txt = card.get_text(" ", strip=True)
                        # Skip paid non-walkin featured promoter ads unless they state walk-in
                        if "FEATURED JOB" in txt.upper() and not self._is_walkin_text(txt):
                            continue
                        if not self._is_walkin_text(txt):
                            continue
                        link_el = card.select_one("a[href*='/jobs/']")
                        href = str(link_el.get("href") or "").strip() if link_el else ""
                        if not href:
                            continue
                        full_url = urljoin("https://www.freshersworld.com", href)
                        if full_url in seen_urls:
                            continue
                        seen_urls.add(full_url)
                        comp_el = card.select_one(".company-name")
                        comp_hint = comp_el.get_text(strip=True) if comp_el else None
                        detail_targets.append((full_url, comp_hint, txt, city_hint))
                except Exception:
                    return

        await asyncio.gather(*(_list_page(u, ch) for u, ch in list_urls), return_exceptions=True)

        async def _detail(item: tuple[str, str | None, str | None, str | None]) -> dict[str, Any] | None:
            url, comp_hint, summary_txt, city_hint = item
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        url,
                        max_retries=1,
                        timeout=httpx.Timeout(10.0, connect=5.0),
                        headers=_polite_headers(),
                    )
                    soup = BeautifulSoup(r.text, "html.parser")
                    ld_title = None
                    ld_comp = comp_hint
                    ld_desc = ""
                    ld_date: str | None = None
                    for ld in soup.select('script[type="application/ld+json"]'):
                        try:
                            payload = json.loads(ld.get_text(strip=True))
                            if isinstance(payload, dict) and payload.get("@type") == "JobPosting":
                                ld_title = str(payload.get("title") or "").strip() or None
                                org = payload.get("hiringOrganization")
                                if isinstance(org, dict) and org.get("name"):
                                    ld_comp = str(org["name"]).strip()
                                ld_desc = strip_html(str(payload.get("description") or ""))
                                ld_date = str(payload.get("datePosted") or "").strip() or None
                                break
                        except Exception:
                            continue
                    body_node = soup.select_one(".job-desc, .job-details-wrapper, #job-description")
                    body_txt = body_node.get_text("\n", strip=True) if body_node else ld_desc
                    combined = "\n".join(
                        p
                        for p in (
                            f"Company: {ld_comp}" if ld_comp else "",
                            f"Role: {ld_title}" if ld_title else "",
                            f"City: {city_hint}" if city_hint else "",
                            body_txt or ld_desc or summary_txt or "",
                        )
                        if p
                    )
                    if self._is_walkin_text(combined):
                        return {
                            "text": combined[:3200],
                            "url": url,
                            "company_hint": ld_comp,
                            "title_hint": ld_title,
                            "published_at": ld_date,
                            "allow_rolling_date": False,
                        }
                except Exception:
                    return None
            return None

        details = await asyncio.gather(*(_detail(it) for it in detail_targets[:180]), return_exceptions=True)
        return [d for d in details if isinstance(d, dict)]

    async def _fetch_shine_walkins(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        """Multi-page (pages 1-10 + 15 city URLs + 2-hop ItemList) Shine.com walk-in crawler."""
        seed_pages: list[tuple[str, str | None]] = [
            ("https://www.shine.com/job-search/walk-in-jobs", None)
        ] + [
            (f"https://www.shine.com/job-search/walk-in-jobs-{p}", None)
            for p in range(2, 11)
        ] + [
            (f"https://www.shine.com/job-search/walk-in-jobs-in-{slug}", city)
            for slug, city in WALKIN_CITY_URL_SLUGS
        ]

        seen_urls: set[str] = set()
        seed_targets: list[tuple[str, str | None]] = []

        async def _scan_list(page_url: str, city_hint: str | None) -> None:
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        page_url,
                        max_retries=1,
                        timeout=httpx.Timeout(12.0, connect=5.0),
                        headers=_polite_headers(),
                    )
                    soup = BeautifulSoup(r.text, "html.parser")
                    for a in soup.select("a[href*='/jobs/']"):
                        href = str(a.get("href") or "").strip().split("?")[0]
                        if not href:
                            continue
                        full_u = urljoin("https://www.shine.com", href)
                        if full_u not in seen_urls:
                            seen_urls.add(full_u)
                            seed_targets.append((full_u, city_hint))
                except Exception:
                    return

        await asyncio.gather(*(_scan_list(u, ch) for u, ch in seed_pages), return_exceptions=True)

        discovered_hop2: list[tuple[str, str | None]] = []
        hits: list[dict[str, Any]] = []

        async def _crawl_detail(
            url: str, city_hint: str | None, collect_related: bool
        ) -> dict[str, Any] | None:
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        url,
                        max_retries=1,
                        timeout=httpx.Timeout(10.0, connect=5.0),
                        headers=_polite_headers(),
                    )
                    soup = BeautifulSoup(r.text, "html.parser")
                    job_ld: dict[str, Any] | None = None
                    for ld in soup.select('script[type="application/ld+json"]'):
                        try:
                            data = json.loads(ld.get_text(strip=True))
                        except Exception:
                            continue
                        if isinstance(data, dict) and data.get("@type") == "JobPosting":
                            job_ld = data
                        elif collect_related and isinstance(data, dict) and data.get("@type") == "ItemList":
                            for el in data.get("itemListElement") or []:
                                u2 = str(el.get("url") or "").strip().split("?")[0]
                                if u2 and u2 not in seen_urls and len(discovered_hop2) < 150:
                                    seen_urls.add(u2)
                                    discovered_hop2.append((u2, city_hint))
                    if not job_ld:
                        return None
                    title = str(job_ld.get("title") or "").strip()
                    org = job_ld.get("hiringOrganization")
                    comp = str(org.get("name") or "").strip() if isinstance(org, dict) else ""
                    desc = strip_html(str(job_ld.get("description") or ""))
                    if not title or not self._is_walkin_text(f"{title}\n{desc}"):
                        return None

                    date_posted_raw = str(job_ld.get("datePosted") or "").strip()
                    fresh_post = True
                    if date_posted_raw:
                        try:
                            dp = datetime.fromisoformat(date_posted_raw.replace("Z", "+00:00"))
                            if dp.astimezone(timezone.utc) < datetime.now(timezone.utc) - timedelta(days=14):
                                fresh_post = False
                        except Exception:
                            pass

                    city_node = soup.select_one("[class*='location'], [class*='city']")
                    city_text = (city_node.get_text(" ", strip=True)[:80] if city_node else "") or city_hint
                    combined = "\n".join(
                        p
                        for p in (
                            f"Company: {comp}" if comp else "",
                            f"Role: {title}",
                            f"City: {city_text}" if city_text else "",
                            desc[:2600],
                        )
                        if p
                    )
                    return {
                        "text": combined,
                        "url": url,
                        "company_hint": comp or None,
                        "title_hint": title,
                        "published_at": date_posted_raw or None,
                        "allow_rolling_date": False,
                    }
                except Exception:
                    return None

        hop1 = await asyncio.gather(
            *(_crawl_detail(u, ch, True) for u, ch in seed_targets[:120]),
            return_exceptions=True,
        )
        for item in hop1:
            if isinstance(item, dict):
                hits.append(item)

        if discovered_hop2:
            hop2 = await asyncio.gather(
                *(_crawl_detail(u, ch, False) for u, ch in discovered_hop2),
                return_exceptions=True,
            )
            for item in hop2:
                if isinstance(item, dict):
                    hits.append(item)
        return hits

    async def _fetch_multi_city_rss_matrix(
        self, client: httpx.AsyncClient, sem: asyncio.Semaphore
    ) -> list[dict[str, Any]]:
        """Polite multi-city Bing RSS walk-in discovery (avoids news.google.com IP rate-limits)."""
        today_ist = today_ist_date()
        seen_urls: set[str] = set()
        candidates: list[dict[str, Any]] = []
        bing_queries: list[tuple[str, str]] = [
            (f'("walk-in drive" OR "walk-in interview") "{city}" (software OR developer OR QA OR data OR IT)', city)
            for city in WALKIN_HUB_CITIES
        ] + [
            (f'site:linkedin.com/posts "walk-in" "{city}"', city)
            for city in WALKIN_HUB_CITIES[:8]
        ] + [
            (f'site:shine.com/jobs "walk-in" "{city}"', city)
            for city in WALKIN_HUB_CITIES[:8]
        ]

        self._status["total_queries"] = len(bing_queries)
        done_q = 0

        async def _query_bing_rss(q: str, city: str) -> list[dict[str, Any]]:
            nonlocal done_q
            b_url = f"https://www.bing.com/search?q={quote_plus(q)}&format=rss"
            out: list[dict[str, Any]] = []
            async with sem:
                try:
                    r = await request_with_retry(
                        client,
                        "GET",
                        b_url,
                        max_retries=1,
                        timeout=httpx.Timeout(10.0, connect=5.0),
                        headers=_polite_headers(),
                    )
                    if "<rss" not in r.text[:400]:
                        return out
                    soup = BeautifulSoup(r.text, "xml")
                    for item in soup.find_all("item")[:40]:
                        title = strip_html(item.title.get_text() if item.title else "")
                        desc = strip_html(item.description.get_text() if item.description else "")
                        link = (item.link.get_text() if item.link else "").strip()
                        pub_raw = (item.pubDate.get_text() if item.pubDate else "").strip() or None
                        if not title or not link or link in seen_urls or is_blocked_walkin_url(link):
                            continue
                        combined = f"{title}\n{desc}" if desc and desc not in title else title
                        if _RECAP_RE.search(combined) or _NON_CORP_SPAM_RE.search(combined):
                            continue
                        if not self._is_walkin_text(combined):
                            continue
                        exp_dt = extract_explicit_walkin_date(combined)
                        if exp_dt is not None and exp_dt < today_ist:
                            continue
                        seen_urls.add(link)
                        out.append(
                            {
                                "text": combined,
                                "url": link,
                                "published_at": pub_raw,
                                "allow_rolling_date": False,
                            }
                        )
                except Exception:
                    return out
                finally:
                    done_q += 1
                    self._status["queries_completed"] = done_q
            return out

        b_results = await asyncio.gather(
            *(_query_bing_rss(q, c) for q, c in bing_queries),
            return_exceptions=True,
        )
        for res in b_results:
            if isinstance(res, list):
                candidates.extend(res)

        return candidates

    async def _fetch_public_feeds_walkins(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        agg = IndiaPublicFeedsAggregator()
        raw_jobs = await agg.fetch_jobs(client)
        hits: list[dict[str, Any]] = []
        for j in raw_jobs:
            combined = f"{j.title}\n{j.description or ''}"
            if self._is_walkin_text(combined):
                hits.append(
                    {
                        "text": f"Company: {j.company_name}\nRole: {j.title}\nLocation: {', '.join(j.locations)}\n{j.description or ''}",
                        "url": j.apply_url,
                        "company_hint": j.company_name,
                        "title_hint": j.title,
                        "allow_rolling_date": True,
                    }
                )
        return hits

    async def run_walkin_sync(self) -> dict[str, Any]:
        """Execute high-volume concurrent 15-city walk-in sync with detailed diagnostics."""
        async with self._lock:
            if self._status.get("status") != "running":
                self.mark_sync_queued()
            started_mono = float(self._status.get("_started_mono") or time.monotonic())

            try:
                sem = asyncio.Semaphore(CRAWL_CONCURRENCY)
                timeout = httpx.Timeout(18.0, connect=5.0)
                async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                    batches = await asyncio.gather(
                        self._fetch_jsearch_matrix(client, sem),
                        self._fetch_adzuna_walkins(client, sem),
                        self._fetch_serper_or_cse_matrix(client, sem),
                        self._fetch_freshersworld_walkins(client, sem),
                        self._fetch_shine_walkins(client, sem),
                        self._fetch_multi_city_rss_matrix(client, sem),
                        self._fetch_public_feeds_walkins(client),
                        return_exceptions=True,
                    )

                raw_candidates: list[dict[str, Any]] = []
                for batch in batches:
                    if isinstance(batch, list):
                        raw_candidates.extend(batch)

                async with AsyncSessionLocal() as session:
                    existing_companies_before = {
                        slug
                        for (slug,) in (await session.execute(select(Company.slug))).all()
                    }
                    existing_jobs = (
                        await session.execute(
                            select(Job, Company)
                            .join(Company, Job.company_id == Company.id)
                            .where(Job.is_active.is_(True), Job.is_walkin.is_(False))
                            .limit(1500)
                        )
                    ).all()
                    for j, c in existing_jobs:
                        if self._is_walkin_text(f"{j.title}\n{j.description or ''}"):
                            raw_candidates.append(
                                {
                                    "text": f"Company: {c.name}\nRole: {j.title}\nLocation: {', '.join(j.locations or ['India'])}\n{j.description or ''}",
                                    "url": j.apply_url,
                                    "company_hint": c.name,
                                    "title_hint": j.title,
                                    "existing_ext_id": j.external_job_id,
                                    "allow_rolling_date": True,
                                }
                            )

                rejected_remote = 0
                rejected_no_city = 0
                rejected_expired = 0
                rejected_other = 0

                today_ist = today_ist_date()
                filtered_raw: list[dict[str, Any]] = []
                seen_raw: set[str] = set()
                for item in raw_candidates:
                    txt = str(item.get("text") or "").strip()
                    if not txt or _RECAP_RE.search(txt) or _NON_CORP_SPAM_RE.search(txt):
                        rejected_other += 1
                        continue
                    fp = str(item.get("url") or txt[:160]).strip().lower()
                    if fp in seen_raw:
                        continue
                    seen_raw.add(fp)
                    filtered_raw.append(item)

                raw_candidates_fetched = len(filtered_raw)
                # Process up to 1,500 unique raw candidates cleanly
                filtered_raw = filtered_raw[:1500]
                self._status["raw_candidates_fetched"] = raw_candidates_fetched
                self._status["fetched"] = raw_candidates_fetched
                self._status["raw_fetched"] = raw_candidates_fetched
                self._status["phase"] = "extracting"

                batch_size = 15
                chunk_list = [
                    filtered_raw[i : i + batch_size]
                    for i in range(0, len(filtered_raw), batch_size)
                ]
                self._status["total_batches"] = len(chunk_list)

                parsed_pairs: list[tuple[dict[str, Any], ParsedWalkinDrive, bool]] = []
                for b_idx, chunk in enumerate(chunk_list, start=1):
                    parsed_batch = await extract_walkins_batch_with_gemini(
                        chunk,
                        allow_undated_fallback=False,
                        allow_office_fallback=False,
                        strict_explicit_date=True,
                    )
                    for raw_item, (parsed, exp_flag) in zip(chunk, parsed_batch):
                        parsed_pairs.append((raw_item, parsed, exp_flag))
                    self._status["batches_processed"] = b_idx

                self._status["phase"] = "upserting"
                parsed_count = 0
                new_inserted = 0
                updated = 0
                seen_keys: set[tuple[str, str, str]] = set()

                async with AsyncSessionLocal() as session:
                    for raw_item, parsed, explicitly_expired in parsed_pairs:
                        raw_text_str = str(raw_item.get("text") or "")
                        if is_virtual_or_remote_walkin(
                            title=parsed.title,
                            raw_text=raw_text_str,
                            walkin_venue=parsed.walkin_venue,
                        ):
                            rejected_remote += 1
                            continue

                        canonical_city = _LOCAL_CITY_ALIASES.get(
                            (parsed.walkin_city or "").lower(),
                            parsed.walkin_city or "",
                        )
                        if canonical_city not in VALID_INDIA_WALKIN_CITIES:
                            rejected_no_city += 1
                            continue

                        if explicitly_expired or parsed.walkin_date is None or parsed.walkin_date < today_ist:
                            rejected_expired += 1
                            continue

                        valid_drive, _reasons = is_valid_walkin_drive(
                            title=parsed.title,
                            raw_text=raw_text_str,
                            walkin_venue=parsed.walkin_venue,
                            walkin_city=canonical_city,
                            walkin_date=parsed.walkin_date,
                            company_name=parsed.company_name,
                        )
                        if not valid_drive:
                            rejected_other += 1
                            continue

                        dedupe_key = (
                            parsed.company_name.lower(),
                            parsed.title.lower(),
                            parsed.walkin_date.isoformat(),
                        )
                        if dedupe_key in seen_keys:
                            continue
                        seen_keys.add(dedupe_key)
                        parsed_count += 1

                        company = await ensure_company(session, parsed.company_name)
                        ext_id = str(
                            raw_item.get("existing_ext_id")
                            or f"walkin-{company.slug}-{parsed.walkin_date.isoformat()}-{hashlib.sha1(parsed.title.encode('utf-8')).hexdigest()[:8]}"
                        )[:128]
                        apply_url, clean_source_url = sanitize_walkin_urls(
                            parsed.source_url,
                            company_name=company.name,
                            title=parsed.title,
                            city=canonical_city,
                            career_portal_url=company.career_portal_url,
                            raw_text=raw_text_str,
                        )

                        _job, created = await normalize_and_upsert_job(
                            session,
                            RawJobPosting(
                                external_job_id=ext_id,
                                company_name=company.name,
                                title=parsed.title,
                                description=raw_text_str[:6000],
                                locations=[f"{canonical_city}, India"],
                                workplace_type="On-site",
                                raw_experience_text=parsed.experience_label,
                                raw_metadata={
                                    "experience_min_years": parsed.min_experience_years,
                                    "experience_max_years": None,
                                    "experience_range": parsed.experience_label,
                                },
                                apply_url=apply_url,
                                posted_at=datetime.now(timezone.utc).isoformat(),
                                is_walkin=True,
                                walkin_date=parsed.walkin_date,
                                walkin_time_slot=parsed.walkin_time_slot,
                                walkin_venue=parsed.walkin_venue,
                                walkin_city=canonical_city,
                                walkin_documents_required=parsed.walkin_documents_required,
                                walkin_poc_details=parsed.walkin_poc_details,
                                walkin_category=parsed.category,
                                source_post_url=clean_source_url,
                            ),
                            company=company,
                            source_type="synced_portal",
                            commit=False,
                        )
                        if created:
                            new_inserted += 1
                        else:
                            updated += 1

                        if parsed_count % 50 == 0:
                            await session.commit()

                    await session.commit()
                    existing_companies_after = {
                        slug
                        for (slug,) in (await session.execute(select(Company.slug))).all()
                    }
                    total_active_walkins = int(
                        (
                            await session.execute(
                                select(func.count(Job.id)).where(
                                    Job.is_active.is_(True),
                                    Job.is_walkin.is_(True),
                                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_ist),
                                )
                            )
                        ).scalar_one()
                        or 0
                    )

                companies_auto = max(
                    0, len(existing_companies_after) - len(existing_companies_before)
                )
                elapsed = round(time.monotonic() - started_mono, 1)
                skipped_total = (
                    rejected_remote + rejected_no_city + rejected_expired + rejected_other
                )
                summary = {
                    "status": "completed",
                    "phase": "done",
                    "raw_candidates_fetched": raw_candidates_fetched,
                    "fetched": raw_candidates_fetched,
                    "raw_fetched": raw_candidates_fetched,
                    "parsed_walkins": parsed_count,
                    "new_inserted": new_inserted,
                    "updated": updated,
                    "rejected_remote": rejected_remote,
                    "rejected_no_city": rejected_no_city,
                    "rejected_expired": rejected_expired,
                    "rejected_other": rejected_other,
                    "skipped_invalid": skipped_total,
                    "companies_auto_created": companies_auto,
                    "total_active_walkins": total_active_walkins,
                    "serper_configured": bool(settings.serper_api_key),
                    "jsearch_configured": bool(settings.jsearch_api_key),
                    "gemini_configured": bool(settings.gemini_api_key),
                    "elapsed_seconds": elapsed,
                }
                self._status.update(
                    {
                        **summary,
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                        "error": None,
                    }
                )
                self._status.pop("_started_mono", None)
                return summary
            except Exception as exc:
                elapsed = round(time.monotonic() - started_mono, 1)
                self._status.update(
                    {
                        "status": "failed",
                        "phase": "error",
                        "error": str(exc),
                        "elapsed_seconds": elapsed,
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._status.pop("_started_mono", None)
                raise


walkin_scout_service = WalkinScoutService()
