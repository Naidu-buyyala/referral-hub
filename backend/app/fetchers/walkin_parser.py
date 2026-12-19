"""Deterministic walk-in interview detector and structured details parser."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.core.timezone import IST_ZONE
from app.fetchers.utils import INDIA_CITY_ALIASES

_WALKIN_KEYWORD_RE = re.compile(
    r"\b(?:walk[\s-]?in(?:\s+(?:interview|drive|hiring))?|hiring\s+drive|mega\s+drive|weekend\s+drive|in[\s-]?person\s+drive)\b",
    re.IGNORECASE,
)

_TIME_SLOT_RE = re.compile(
    r"(?:(?:🕙|🕒|⏰|time|timings?)\s*[:\-]?\s*)?("
    r"\d{1,2}(?:[:.]\d{2})?\s*(?:AM|PM)\s*(?:-|–|—|to)\s*\d{1,2}(?:[:.]\d{2})?\s*(?:AM|PM)(?:\s*IST)?"
    r"|(?:from\s+)?\d{1,2}(?:[:.]\d{2})?\s*(?:AM|PM)(?:\s*onwards)?(?:\s*IST)?"
    r")",
    re.IGNORECASE,
)

_VENUE_RE = re.compile(
    r"(?:(?:📍|🏢)\s*(?:(?:venue|location|address|walk[\s-]?in\s+(?:venue|location|address)|interview\s+(?:venue|location|address))\s*[:\-]?\s*)?|(?:venue|address|location|walk[\s-]?in\s+(?:venue|location|address)|interview\s+(?:venue|location|address))\s*[:\-]\s*)([^\n💼🕒🕙⏰📅💰📞]{8,280})",
    re.IGNORECASE,
)

_POC_RE = re.compile(
    r"(?:(?:📞|☎️)\s*(?:(?:for\s+queries|queries|contact(?:\s+person)?|hr(?:\s+contact)?|poc)\s*[:\-]?\s*)?|(?:poc|hr(?:\s+contact)?|contact(?:\s+person)?|coordinator|for\s+queries|queries|reference\s+code|walk[\s-]?in\s+code)\s*[:\-]\s*)([^\n]{3,160})",
    re.IGNORECASE,
)

_MONTH_NAMES_RE = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

_MULTI_DAY_DMY_RANGE_RE = re.compile(
    rf"\b\d{{1,2}}\s*(?:&|and|-|–|—|to)\s*(\d{{1,2}})\s+({_MONTH_NAMES_RE}),?\s*(\d{{4}})\b",
    re.IGNORECASE,
)
_MULTI_DAY_MDY_RANGE_RE = re.compile(
    rf"\b({_MONTH_NAMES_RE})\s+\d{{1,2}}\s*(?:&|and|-|–|—|to)\s*(\d{{1,2}}),?\s*(\d{{4}})\b",
    re.IGNORECASE,
)
_MULTI_DAY_DM_NOYR_RANGE_RE = re.compile(
    rf"\b\d{{1,2}}\s*(?:&|and|-|–|—|to)\s*(\d{{1,2}})\s+({_MONTH_NAMES_RE})\b(?!,?\s*\d{{4}})",
    re.IGNORECASE,
)

_DATE_PATTERNS = (
    re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"),
    re.compile(rf"\b(\d{{1,2}}\s+{_MONTH_NAMES_RE},?\s+\d{{4}})\b", re.I),
    re.compile(rf"\b({_MONTH_NAMES_RE}\s+\d{{1,2}},?\s+\d{{4}})\b", re.I),
    re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b"),
    re.compile(rf"\b(\d{{1,2}}\s+{_MONTH_NAMES_RE})\b", re.I),
    re.compile(rf"\b({_MONTH_NAMES_RE}\s+\d{{1,2}})\b", re.I),
)

DEFAULT_WALKIN_DOCUMENTS: list[str] = [
    "Updated Resume (2 hard copies)",
    "Government Photo ID (Aadhaar / PAN / Passport)",
    "Recent Passport-Size Photograph",
]

WALKIN_CATEGORIES: tuple[str, ...] = (
    "Software & IT",
    "QA & Testing",
    "Data & AI",
    "Cloud & Infra",
    "Operations & Support",
    "Finance & Business",
)

_CATEGORY_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "QA & Testing",
        re.compile(
            r"\b(?:qa|sdet|testing|test\s+engineer|automation\s+test|manual\s+test|quality\s+assurance|selenium|playwright|appium)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Data & AI",
        re.compile(
            r"\b(?:data\s+scientist|data\s+engineer|data\s+analyst|analytics|power\s*bi|tableau|machine\s+learning|artificial\s+intelligence|llm|nlp|mlops|etl|genai)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Cloud & Infra",
        re.compile(
            r"\b(?:devops|sre|cloud|aws|azure|gcp|kubernetes|docker|linux|network\s+engineer|sysadmin|system\s+admin|infrastructure|cyber\s*security|soc\s+analyst|noc|helpdesk|it\s+support|desktop\s+support|dba)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Finance & Business",
        re.compile(
            r"\b(?:finance|accountant|accounts|audit|taxation|payroll|gst|banking|sales|business\s+development|bda|bde|marketing|hr\b|talent\s+acquisition|recruiter|compliance|financial|record\s+to\s+report|procure\s+to\s+pay|r2r|p2p|o2c)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Operations & Support",
        re.compile(
            r"\b(?:operations|bpo|customer\s+support|technical\s+support|voice\s+process|non[\s-]?voice|chat\s+process|back\s+office|supply\s+chain|logistics|service\s+desk|process\s+executive|customer\s+service)\b",
            re.IGNORECASE,
        ),
    ),
)


def classify_walkin_category(
    title: str,
    description: str | None = None,
    explicit_category: str | None = None,
) -> str:
    """Classify a walk-in role into one of the 6 standardized Indian walk-in categories."""
    if explicit_category and explicit_category.strip() in WALKIN_CATEGORIES:
        return explicit_category.strip()
    combined = f"{title}\n{description or ''}"
    for cat, pat in _CATEGORY_RULES:
        if pat.search(combined):
            return cat
    return "Software & IT"


@dataclass(frozen=True)
class WalkinDetails:
    is_walkin: bool
    walkin_date: date | None = None
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None
    walkin_documents_required: list[str] | None = None
    walkin_poc_details: str | None = None


def normalize_date_text(raw_val: str) -> str:
    """Normalize ordinal suffixes, parenthetical weekdays, and multi-day date ranges."""
    text = re.sub(r"(\d{1,2})(?:st|nd|rd|th)\b", r"\1", str(raw_val), flags=re.I)
    text = re.sub(
        r"\(\s*(?:monday|mon|tuesday|tue|tues|wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun)\s*\)",
        " ",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\b(?:monday|mon|tuesday|tue|tues|wednesday|wed|thursday|thu|thur|thurs|friday|fri|saturday|sat|sunday|sun)\s*,\s*",
        " ",
        text,
        flags=re.I,
    )
    # Collapse multi-day drive ranges (e.g. "7 & 8 Dec 2026") to their end date ("8 Dec 2026")
    text = _MULTI_DAY_DMY_RANGE_RE.sub(lambda m: f"{m.group(1)} {m.group(2)} {m.group(3)}", text)
    text = _MULTI_DAY_MDY_RANGE_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}, {m.group(3)}", text)
    text = _MULTI_DAY_DM_NOYR_RANGE_RE.sub(lambda m: f"{m.group(1)} {m.group(2)}", text)
    text = re.sub(r"\s+", " ", text).strip(" ,")
    return text


def parse_walkin_date_value(
    raw_val: date | datetime | str | None,
    *,
    reference_date: date | None = None,
) -> date | None:
    if raw_val is None:
        return None
    if isinstance(raw_val, datetime):
        return raw_val.date()
    if isinstance(raw_val, date):
        return raw_val
    text = normalize_date_text(str(raw_val).strip())
    if not text:
        return None
    m_iso = re.match(r"^(\d{4}-\d{2}-\d{2})", text)
    if m_iso:
        try:
            return date.fromisoformat(m_iso.group(1))
        except ValueError:
            return None
    for fmt in (
        "%d %b %Y",
        "%d %B %Y",
        "%d %b, %Y",
        "%d %B, %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%b %d %Y",
        "%B %d %Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%d.%m.%Y",
        "%m/%d/%Y",
        "%m-%d-%Y",
    ):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    current_year = (reference_date or datetime.now(IST_ZONE).date()).year
    for fmt_no_yr in ("%d %b", "%d %B", "%b %d", "%B %d"):
        try:
            dt = datetime.strptime(f"{text} {current_year}", f"{fmt_no_yr} %Y").date()
            return dt
        except ValueError:
            continue
    return None


def extract_explicit_dates_from_text(
    raw_text: str,
    *,
    reference_date: date | None = None,
) -> list[date]:
    """Extract all explicit calendar dates from normalized text (resolving multi-day ranges to end date)."""
    normalized = normalize_date_text(raw_text)
    if not normalized:
        return []
    found: list[date] = []
    seen_spans: list[tuple[int, int]] = []
    for pat in _DATE_PATTERNS:
        for m in pat.finditer(normalized):
            span = m.span(1)
            if any(not (span[1] <= s0 or span[0] >= s1) for s0, s1 in seen_spans):
                continue
            parsed = parse_walkin_date_value(m.group(1), reference_date=reference_date)
            if parsed is not None:
                seen_spans.append(span)
                found.append(parsed)
    return found


def _normalize_city(raw_city: str | None, fallback_locations: list[str] | None = None) -> str | None:
    if raw_city and raw_city.strip():
        c = raw_city.strip()
        return INDIA_CITY_ALIASES.get(c.lower(), c)[:100]
    for loc in fallback_locations or []:
        low = loc.strip().lower()
        for alias, canonical in INDIA_CITY_ALIASES.items():
            if alias in low:
                return canonical[:100]
    return None


def extract_walkin_details(
    *,
    title: str,
    description: str | None = None,
    locations: list[str] | None = None,
    explicit_is_walkin: bool | None = None,
    explicit_date: date | datetime | str | None = None,
    explicit_time_slot: str | None = None,
    explicit_venue: str | None = None,
    explicit_city: str | None = None,
    explicit_documents: list[str] | None = None,
    explicit_poc: str | None = None,
    raw_metadata: dict[str, Any] | None = None,
) -> WalkinDetails:
    """Detect walk-in interview drives and extract structured venue/date/slot fields."""
    meta = raw_metadata or {}
    combined = f"{title}\n{description or ''}"
    detected_kw = bool(_WALKIN_KEYWORD_RE.search(combined))

    is_walkin = bool(
        explicit_is_walkin
        or meta.get("is_walkin")
        or detected_kw
    )
    if not is_walkin:
        return WalkinDetails(is_walkin=False)

    w_date = parse_walkin_date_value(explicit_date or meta.get("walkin_date"))
    if w_date is None:
        extracted_dates = extract_explicit_dates_from_text(combined)
        if extracted_dates:
            w_date = extracted_dates[0]

    w_slot = (explicit_time_slot or meta.get("walkin_time_slot") or "").strip() or None
    if w_slot is None:
        m_slot = _TIME_SLOT_RE.search(combined)
        if m_slot:
            w_slot = re.sub(r"\s+", " ", m_slot.group(1)).strip()[:120]

    w_venue = (explicit_venue or meta.get("walkin_venue") or "").strip() or None
    if w_venue is None:
        m_venue = _VENUE_RE.search(combined)
        if m_venue:
            w_venue = re.sub(r"\s+", " ", m_venue.group(1)).strip(" ,;:")

    w_city = _normalize_city(explicit_city or meta.get("walkin_city"), locations)
    if w_city is None and w_venue:
        w_city = _normalize_city(None, [w_venue])

    raw_docs = explicit_documents or meta.get("walkin_documents_required")
    if isinstance(raw_docs, list):
        w_docs = [str(d).strip() for d in raw_docs if str(d).strip()][:10]
    else:
        w_docs = list(DEFAULT_WALKIN_DOCUMENTS)

    w_poc = (explicit_poc or meta.get("walkin_poc_details") or "").strip() or None
    if w_poc is None:
        m_poc = _POC_RE.search(combined)
        if m_poc:
            w_poc = re.sub(r"\s+", " ", m_poc.group(1)).strip(" ,;:")[:255]

    return WalkinDetails(
        is_walkin=True,
        walkin_date=w_date,
        walkin_time_slot=w_slot,
        walkin_venue=w_venue,
        walkin_city=w_city,
        walkin_documents_required=w_docs or list(DEFAULT_WALKIN_DOCUMENTS),
        walkin_poc_details=w_poc,
    )
