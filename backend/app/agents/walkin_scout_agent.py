"""Autonomous Web-Discovering & Adaptive-Crawling Walk-in Scout Agent."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote_plus, urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from app.agents.base_scout import (
    AdaptiveFetchResult,
    BaseAutonomousScoutAgent,
    GroundedSearchResult,
    extract_domain,
    is_playwright_available,
)
from app.core.config import get_settings
from app.core.timezone import now_ist, today_ist
from app.db.session import AsyncSessionLocal
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.utils import DEFAULT_HEADERS, strip_html
from app.fetchers.walkin_parser import (
    DEFAULT_WALKIN_DOCUMENTS,
    classify_walkin_category,
    extract_explicit_dates_from_text,
    parse_walkin_date_value,
)
from app.fetchers.walkin_scout import (
    DEFAULT_TIME_SLOT,
    FALLBACK_PHYSICAL_VENUE,
    ParsedWalkinDrive,
    WalkinScoutService,
    _BROWSER_USER_AGENTS,
    _INVALID_VENUE_VALUE_RE,
    _LOCAL_CITY_ALIASES,
    _build_parsed_drive,
    _parse_post_timestamp,
    extract_cities_from_venue,
    is_blocked_walkin_url,
    is_valid_walkin_company,
    is_valid_walkin_title,
    is_virtual_or_remote_walkin,
    next_business_day_ist,
    sanitize_walkin_urls,
)
from app.schemas.job import RawJobPosting
from app.services.job_ingestion_service import ensure_company, normalize_and_upsert_job

logger = logging.getLogger(__name__)
settings = get_settings()

AGENT_DISCOVERY_CONCURRENCY = 3
LINKEDIN_GUEST_CONCURRENCY = 3
SERPER_MAX_PAGES = 3
SERPER_RESULTS_PER_PAGE = 30
GEMINI_BATCH_SIZE = 9

_DEFAULT_INDIA_HUB_CITIES: tuple[str, ...] = (
    "Hyderabad",
    "Bengaluru",
    "Pune",
    "Chennai",
    "Gurugram",
    "Noida",
    "Mumbai",
    "Kolkata",
)
_LINKEDIN_WALKIN_KEYWORDS: tuple[str, ...] = (
    "Walk In",
    "Walk-in Drive",
    "Walkin Interview",
)
_LINKEDIN_PAGINATION_OFFSETS: tuple[int, ...] = (0, 25, 50, 75, 100)

_WALKIN_BODY_INDICATOR_RE = re.compile(
    r"\b(?:walk[\s-]?in|walkin|direct\s+interview|spot\s+offer|hiring\s+drive|interview\s+date)\b|\bvenue\s*:",
    re.IGNORECASE,
)
_ONGOING_WEEKDAY_RE = re.compile(
    r"\b(?:mon(?:day)?\s*(?:to|thru|-|–)\s*(?:fri(?:day)?|sat(?:urday)?)|all\s+weekdays|weekdays\s+walk[\s-]?in|every\s+weekday)\b",
    re.IGNORECASE,
)
_MULTI_ROLE_LINE_RE = re.compile(
    r"^\s*(?:(?:\d{1,2}[.)]\s*)|(?:[-•*]\s+))([A-Za-z][^\n]{2,115})$"
)
_ROLE_INLINE_EXP_RE = re.compile(
    r"(?:[\(\[\-–|]\s*)?(\d{1,2}\s*(?:[-–to]+\s*\d{1,2}|\+)\s*(?:years?|yrs?))\s*[\)\]]?",
    re.IGNORECASE,
)
_DOC_SECTION_HEADER_RE = re.compile(
    r"^(?:documents?\s+required|things\s+to\s+carry|carry\s+the\s+following|must\s+carry|eligibility|perks|benefits|interview\s+process)\b",
    re.IGNORECASE,
)
_DOC_OR_META_LINE_RE = re.compile(
    r"^(?:updated\s+resume|resume|cv|photo\s*id|govt\s*id|government\s+id|aadha?r|pan\s+card|passport|payslips?|salary\s+slips?|marksheets?|certificates?|passport\s+size\s+photo|venue|location|address|time|timings?|date|contact|hr\s+name|note|shift|ctc|salary)\b",
    re.IGNORECASE,
)


def is_within_recent_post_days(
    published_at: datetime | str | None,
    *,
    days: int = 7,
    reference_date: date | None = None,
) -> bool:
    """Return True when a post's publication timestamp is verified within the past `days` IST days."""
    pub_dt = _parse_post_timestamp(published_at)
    if pub_dt is None:
        return False
    today = reference_date or today_ist()
    age_days = (today - pub_dt.date()).days
    return -1 <= age_days <= days


def split_multi_role_positions(text: str) -> list[tuple[str, str | None]]:
    """Extract distinct role lines from multi-position walk-in posts.

    Returns a list of ``(clean_role_title, inline_experience_text)`` when at least
    two distinct valid roles are listed, or ``[]`` for single-role posts.
    """
    if not text or not text.strip():
        return []

    roles: list[tuple[str, str | None]] = []
    seen_titles: set[str] = set()
    in_non_role_section = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            in_non_role_section = False
            continue
        if _DOC_SECTION_HEADER_RE.match(line):
            in_non_role_section = True
            continue
        if re.match(r"^(?:open\s+positions|openings|hiring\s+for|roles|positions|vacancies)\b", line, re.I):
            in_non_role_section = False
            continue
        if in_non_role_section:
            continue

        m = _MULTI_ROLE_LINE_RE.match(raw_line)
        if not m:
            continue
        body = m.group(1).strip(" ,;:-")
        if not body or _DOC_OR_META_LINE_RE.match(body):
            continue

        exp_match = _ROLE_INLINE_EXP_RE.search(body)
        exp_text = exp_match.group(1).strip() if exp_match else None
        title_clean = _ROLE_INLINE_EXP_RE.sub("", body).strip(" ,;:-|()[]")
        title_clean = re.sub(r"\s+", " ", title_clean).strip()

        if len(title_clean) < 4 or len(title_clean) > 105:
            continue
        ok_title, _ = is_valid_walkin_title(title_clean)
        if not ok_title:
            continue
        low = title_clean.lower()
        if low in seen_titles:
            continue
        seen_titles.add(low)
        roles.append((title_clean, exp_text))

    return roles if len(roles) >= 2 else []


def extract_walkins_from_full_body(
    item: dict[str, Any],
    *,
    reference_date: date | None = None,
    canonical_city_filter: str | None = None,
) -> tuple[list[WalkinExtractionSchema], int]:
    """Deterministically inspect a full job description body & expand multi-role walk-ins.

    Returns ``(extraction_items, multi_role_extra_count)``.
    """
    today = reference_date or today_ist()
    text = str(item.get("text") or "").strip()
    if not text or not _WALKIN_BODY_INDICATOR_RE.search(text):
        return [], 0

    url = str(item.get("url") or "").strip() or None
    published_at = item.get("published_at")

    parsed, expired = _build_parsed_drive(
        text=text,
        source_post_url=url,
        ai_out=None,
        allow_rolling_fallback=False,
        allow_office_fallback=False,
        company_hint=item.get("company_hint"),
        title_hint=item.get("title_hint"),
        city_hint=item.get("city_hint"),
        reference_date=today,
        post_published_at=published_at,
        strict_explicit_date=True,
    )

    if canonical_city_filter and parsed.walkin_city and parsed.walkin_city.lower() != canonical_city_filter.lower():
        return [], 0

    resolved_date = parsed.walkin_date if (parsed.walkin_date and not expired) else None
    if resolved_date is None and not expired:
        explicit_dates = extract_explicit_dates_from_text(text, reference_date=today)
        if (
            not explicit_dates
            and _ONGOING_WEEKDAY_RE.search(text)
            and is_within_recent_post_days(published_at, days=7, reference_date=today)
        ):
            resolved_date = next_business_day_ist(today)

    date_iso = resolved_date.isoformat() if resolved_date else None
    multi_roles = split_multi_role_positions(text)

    if multi_roles:
        schemas: list[WalkinExtractionSchema] = []
        for role_title, role_exp in multi_roles:
            exp_parsed = extract_experience_range(
                title=role_title,
                description=role_exp or role_title,
            )
            single_min = int(exp_parsed.min_experience_years or 0)
            exp_label = role_exp or f"{single_min}+ yrs"
            schemas.append(
                WalkinExtractionSchema(
                    company_name=parsed.company_name,
                    title=role_title,
                    walkin_date_iso=date_iso,
                    walkin_time_slot=parsed.walkin_time_slot,
                    walkin_venue=parsed.walkin_venue,
                    walkin_city=parsed.walkin_city,
                    experience_text=exp_label,
                    min_experience_years=single_min,
                    walkin_poc_details=parsed.walkin_poc_details,
                    documents_required=parsed.walkin_documents_required,
                    source_url=parsed.source_url,
                    raw_snippet=text[:1500],
                )
            )
        return schemas, len(schemas) - 1

    single = WalkinExtractionSchema(
        company_name=parsed.company_name,
        title=parsed.title,
        walkin_date_iso=date_iso,
        walkin_time_slot=parsed.walkin_time_slot,
        walkin_venue=parsed.walkin_venue,
        walkin_city=parsed.walkin_city,
        experience_text=parsed.experience_label,
        min_experience_years=parsed.min_experience_years,
        walkin_poc_details=parsed.walkin_poc_details,
        documents_required=parsed.walkin_documents_required,
        source_url=parsed.source_url,
        raw_snippet=text[:1500],
    )
    return [single], 0

_GROUNDING_QUERY_TEMPLATES: tuple[tuple[str, str], ...] = (
    ("Hyderabad", "walk-in interview drive Hyderabad Software IT QA Data Cloud"),
    ("Bengaluru", "walk-in interview drive Bengaluru Bangalore Software IT QA Support"),
    ("Pune", "walk-in interview drive Pune Software IT HR Operations QA"),
    ("Chennai", "walk-in interview drive Chennai Software IT Freshers Walk-in"),
    ("Gurugram & Noida", "walk-in interview drive Gurugram Noida Delhi NCR Software IT Sales Support"),
    ("Mumbai", "walk-in interview drive Mumbai Software IT HR Operations Freshers"),
    ("Kolkata", "walk-in interview drive Kolkata Software IT Support QA"),
    ("India Portals", 'walk-in interview drive India (site:linkedin.com/posts OR site:naukri.com OR site:apna.co OR site:quikr.com OR site:foundit.in OR site:timesjobs.com)'),
)

_SEED_PORTAL_URLS: tuple[tuple[str, str, str], ...] = (
    ("linkedin.com", "https://in.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords=walk-in&location=Bengaluru%2C%20India&f_TPR=r604800", "linkedin_guest_api"),
    ("apna.co", "https://apna.co/jobs?search=walk%20in", "seed_portal"),
    ("naukri.com", "https://www.naukri.com/walkin-jobs", "seed_portal"),
    ("quikr.com", "https://www.quikr.com/jobs", "seed_portal"),
    ("simplyhired.co.in", "https://www.simplyhired.co.in/search?q=walk-in+interview&l=India", "seed_portal"),
    ("in.indeed.com", "https://in.indeed.com/jobs?q=walk+in+interview&l=India", "seed_portal"),
    ("foundit.in", "https://www.foundit.in/search/walk-in-jobs", "seed_portal"),
    ("timesjobs.com", "https://www.timesjobs.com/candidate/job-search.html?searchType=personalizedSearch&from=submit&txtKeywords=walk+in", "seed_portal"),
)


class WalkinExtractionSchema(BaseModel):
    """Strict structured walk-in extraction payload validated against zero-fabrication rules."""

    company_name: str = Field(..., description="Verified hiring employer name. Never use 'Hiring Employer' or job board names.")
    title: str = Field(..., description="Clean role title (6-110 chars, no truncated prefixes or 'Interview Venue:' labels).")
    walkin_date_iso: str | None = Field(
        default=None,
        description="Explicit upcoming drive date YYYY-MM-DD >= today IST. Leave null if missing or expired.",
    )
    walkin_time_slot: str | None = Field(default=None, description="Explicit reporting time window e.g. '10:00 AM - 2:00 PM IST'.")
    walkin_venue: str = Field(..., description="Physical office address / tech park including the Indian city name.")
    walkin_city: str = Field(..., description="Canonical Indian city matching walkin_venue (Bengaluru, Hyderabad, Gurugram, Mumbai, etc.).")
    experience_text: str | None = Field(default=None, description="Raw required experience text e.g. '2-5 years'.")
    min_experience_years: int | None = Field(default=None, ge=0, le=30)
    walkin_poc_details: str | None = Field(default=None)
    documents_required: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    source_url: str | None = Field(default=None, description="Direct source URL from grounded or crawled results.")
    raw_snippet: str = Field(default="", description="Exact factual snippet/evidence from the source.")


class WalkinBatchExtraction(BaseModel):
    drives: list[WalkinExtractionSchema] = Field(default_factory=list)


class ValidatedWalkinDecision(BaseModel):
    accepted: bool
    review_status: str = "approved"  # "approved" | "pending_review"
    rejection_bucket: str | None = None  # "expired" | "invalid"
    rejection_reason: str | None = None
    parsed_drive: ParsedWalkinDrive | None = None


class WalkinScoutAgent(BaseAutonomousScoutAgent):
    """Autonomous web-discovering & 3-tier adaptive-crawling Walk-in Scout Agent."""

    agent_name = "walkin_scout_agent"

    def __init__(self) -> None:
        super().__init__(mode="walkins")

    def build_queries(self, *, city: str | None = None) -> list[tuple[str, str]]:
        now_dt = now_ist()
        month_year = now_dt.strftime("%B %Y")
        today_str = now_dt.strftime("%d %B %Y")

        clean_city = (city or "").strip()
        if clean_city and clean_city.lower() not in ("all", "all_india", "all cities"):
            canonical = _LOCAL_CITY_ALIASES.get(clean_city.lower(), clean_city)
            return [
                (
                    canonical,
                    f'walk-in interview drive "{canonical}" (Software OR IT OR HR OR QA OR Data OR Sales) {month_year}',
                ),
                (
                    f"{canonical} LinkedIn & Portals",
                    f'site:linkedin.com/posts OR site:naukri.com OR site:apna.co "walk-in" "{canonical}" ("{month_year}" OR "{today_str}")',
                ),
                (
                    f"{canonical} Company Careers",
                    f'("walk-in drive" OR "hiring drive") "{canonical}" {month_year} official careers venue',
                ),
            ]

        return [
            (region, f"{base_q} {month_year}")
            for region, base_q in _GROUNDING_QUERY_TEMPLATES
        ]

    async def discover_sources_via_grounding(
        self,
        *,
        city: str | None = None,
    ) -> tuple[list[GroundedSearchResult], dict[str, dict[str, str]], bool]:
        """Step 1: Discover new websites & walk-in URLs via Gemini Grounding + high-yield seeds."""
        queries = self.build_queries(city=city)
        self._status["queries_total"] = len(queries)
        discovered_urls: dict[str, dict[str, str]] = {}

        # Register high-yield seed portals cleanly
        for domain, sample_url, src_type in _SEED_PORTAL_URLS:
            discovered_urls[domain] = {
                "domain": domain,
                "sample_url": sample_url,
                "source_type": src_type,
            }
            self.upsert_discovered_website_telemetry(
                domain=domain,
                sample_url=sample_url,
                source_type=src_type,
                tier_used="pending",
                status="active",
            )

        cur_settings = get_settings()
        if not cur_settings.gemini_api_key:
            self.append_log(
                "GEMINI_API_KEY missing in backend/.env — skipping Grounding URL discovery, running Tier 1/2 adaptive crawl on seed portals."
            )
            return [], discovered_urls, True

        self.append_log(
            f"Step 1: Autonomous source discovery via Gemini Search Grounding ({cur_settings.gemini_model})..."
        )
        system_prompt = (
            f"Today's date in India (IST) is {today_ist().isoformat()}.\n"
            "Search the web for REAL upcoming physical walk-in interview drives in India across LinkedIn posts, Naukri, Apna, Indeed, SimplyHired, Quikr, Foundit, TimesJobs, and official company career pages.\n"
            "Report ONLY drives with an explicit upcoming date >= today IST, real employer name, role title, and physical office venue + city in India."
        )

        first_region, first_query = queries[0]
        first_res = await self.grounded_search(
            first_query, region=first_region, system_instruction=system_prompt
        )
        self._status["queries_run"] = 1

        if first_res.error and any(
            tok in first_res.error for tok in ("429", "RESOURCE_EXHAUSTED", "quota", "billing")
        ):
            self.append_log(
                "[Fallback] Gemini Search Grounding returned 429 RESOURCE_EXHAUSTED (requires Cloud Billing). Escalating to Tier 1/2 Adaptive Crawl across seed portals & LinkedIn Guest API..."
            )
            return [], discovered_urls, True

        findings: list[GroundedSearchResult] = [first_res]
        if first_res.error:
            self.append_log(f"[{first_region}] Search error: {first_res.error[:120]}")
        else:
            self.append_log(
                f"[{first_region}] Grounded {len(first_res.sources)} sources ({len(first_res.summary_text)} chars)."
            )

        sem = asyncio.Semaphore(AGENT_DISCOVERY_CONCURRENCY)

        async def _probe(region: str, q_str: str) -> GroundedSearchResult:
            async with sem:
                res = await self.grounded_search(
                    q_str, region=region, system_instruction=system_prompt
                )
                self._status["queries_run"] = int(self._status.get("queries_run") or 0) + 1
                if res.error:
                    self.append_log(f"[{region}] Search error: {res.error[:120]}")
                else:
                    self.append_log(
                        f"[{region}] Grounded {len(res.sources)} sources ({len(res.summary_text)} chars)."
                    )
                return res

        if len(queries) > 1:
            rest = await asyncio.gather(*(_probe(r, q) for r, q in queries[1:]))
            findings.extend(rest)

        for f in findings:
            for src in f.sources:
                if not src.uri or is_blocked_walkin_url(src.uri):
                    continue
                dom = extract_domain(src.uri)
                if not dom or "vertexaisearch.cloud.google.com" in dom:
                    continue
                if dom not in discovered_urls:
                    src_type = "company_careers" if "careers" in src.uri.lower() else "grounded_discovery"
                    discovered_urls[dom] = {
                        "domain": dom,
                        "sample_url": src.uri,
                        "source_type": src_type,
                    }
                    self.upsert_discovered_website_telemetry(
                        domain=dom,
                        sample_url=src.uri,
                        source_type=src_type,
                        tier_used="pending",
                        status="active",
                    )

        return findings, discovered_urls, all(f.error for f in findings)

    async def _fetch_linkedin_guest_walkins(
        self,
        client: httpx.AsyncClient,
        *,
        cities: list[str],
        jitter_range: tuple[float, float] = (0.8, 1.4),
        keywords: tuple[str, ...] = _LINKEDIN_WALKIN_KEYWORDS,
        offsets: tuple[int, ...] = _LINKEDIN_PAGINATION_OFFSETS,
        max_detail_fetches: int = 450,
    ) -> list[dict[str, Any]]:
        """Tier 1: Deep LinkedIn Guest Jobs pagination (`start=0..100`) & full-body fetcher."""
        out: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        sem = asyncio.Semaphore(LINKEDIN_GUEST_CONCURRENCY)
        hub_cities = cities or list(_DEFAULT_INDIA_HUB_CITIES)

        def _rot_headers() -> dict[str, str]:
            return {
                **DEFAULT_HEADERS,
                "User-Agent": random.choice(_BROWSER_USER_AGENTS),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            }

        async def _get_with_polite_retry(url: str) -> httpx.Response | None:
            for attempt in range(3):
                try:
                    if jitter_range[1] > 0:
                        await asyncio.sleep(random.uniform(*jitter_range))
                    r = await client.get(
                        url,
                        headers=_rot_headers(),
                        timeout=httpx.Timeout(12.0, connect=5.0),
                    )
                    if r.status_code == 429:
                        backoff = (
                            (2.0 ** attempt) + random.uniform(0.2, 0.8)
                            if jitter_range[1] > 0
                            else 0.01
                        )
                        await asyncio.sleep(backoff)
                        continue
                    return r
                except Exception:
                    return None
            return None

        def _parse_guest_cards(html: str) -> list[tuple[str, str, str, str | None, str]]:
            soup = BeautifulSoup(html, "html.parser")
            parsed_cards: list[tuple[str, str, str, str | None, str]] = []
            for card in soup.select("li"):
                link_el = card.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
                href = str(link_el.get("href") or "").split("?")[0] if link_el else ""
                m_id = re.search(r"-(\d{7,12})(?:/|$)", href) or re.search(r"/view/(\d+)", href)
                if not m_id:
                    continue
                job_id = m_id.group(1)
                title_el = card.select_one("h3.base-search-card__title")
                comp_el = card.select_one("h4.base-search-card__subtitle")
                time_el = card.select_one("time[datetime]")
                title = title_el.get_text(" ", strip=True) if title_el else ""
                comp = comp_el.get_text(" ", strip=True) if comp_el else ""
                pub_dt = str(time_el.get("datetime") or "").strip() if time_el else None
                if title and comp:
                    parsed_cards.append(
                        (job_id, title, comp, pub_dt, href or f"https://in.linkedin.com/jobs/view/{job_id}")
                    )
            return parsed_cards

        async def _paginate_city_keyword(loc_query: str, kw: str) -> list[tuple[str, str, str, str | None, str]]:
            collected: list[tuple[str, str, str, str | None, str]] = []
            for st_offset in offsets:
                url = (
                    "https://in.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
                    f"?keywords={quote_plus(kw)}&location={quote_plus(loc_query)}&f_TPR=r604800&start={st_offset}"
                )
                async with sem:
                    r = await _get_with_polite_retry(url)
                self._status["pages_paginated"] = int(self._status.get("pages_paginated") or 0) + 1
                if r is None or r.status_code != 200 or not r.text:
                    break
                page_cards = _parse_guest_cards(r.text)
                if not page_cards:
                    break
                collected.extend(page_cards)
                if len(page_cards) < 5:
                    break
            return collected

        search_targets: list[tuple[str, str]] = [
            (f"{c}, India", kw) for c in hub_cities[:8] for kw in keywords
        ]
        # Stagger batches across Semaphore(3)
        search_results = await asyncio.gather(
            *(_paginate_city_keyword(loc_q, kw) for loc_q, kw in search_targets),
            return_exceptions=True,
        )

        card_tuples: list[tuple[str, str, str, str | None, str]] = []
        for batch in search_results:
            if not isinstance(batch, list):
                continue
            for item in batch:
                if item[0] not in seen_ids:
                    seen_ids.add(item[0])
                    card_tuples.append(item)

        async def _fetch_detail(
            job_id: str,
            title: str,
            comp: str,
            pub_dt: str | None,
            view_url: str,
        ) -> dict[str, Any] | None:
            async with sem:
                detail_url = f"https://in.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
                try:
                    r = await _get_with_polite_retry(detail_url)
                    self._status["full_descriptions_read"] = int(
                        self._status.get("full_descriptions_read") or 0
                    ) + 1
                    if r is None or r.status_code != 200:
                        return None
                    soup = BeautifulSoup(r.text, "html.parser")
                    desc_el = soup.select_one(".show-more-less-html__markup, .description__text")
                    desc_txt = strip_html(str(desc_el)) if desc_el else strip_html(r.text)
                    loc_el = soup.select_one(".topcard__flavor--bullet")
                    loc_txt = loc_el.get_text(" ", strip=True) if loc_el else ""
                    # Put desc_txt BEFORE City fallback so an explicit Venue/Address inside desc takes priority
                    combined = "\n".join(
                        p
                        for p in (
                            f"Company: {comp}",
                            f"Role: {title}",
                            desc_txt[:6000],
                            f"City: {loc_txt}" if loc_txt else "",
                        )
                        if p
                    )
                    if not _WALKIN_BODY_INDICATOR_RE.search(combined):
                        return None
                    return {
                        "text": combined,
                        "url": view_url,
                        "company_hint": comp,
                        "title_hint": title,
                        "published_at": pub_dt,
                        "domain": "linkedin.com",
                    }
                except Exception:
                    return None

        details = await asyncio.gather(*(_fetch_detail(*t) for t in card_tuples[:max_detail_fetches]))
        for d in details:
            if isinstance(d, dict):
                out.append(d)

        self.upsert_discovered_website_telemetry(
            domain="linkedin.com",
            sample_url="https://in.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search",
            source_type="linkedin_guest_api",
            tier_used="tier1_httpx",
            status="active",
        )
        return out

    async def _fetch_serper_full_body_matrix(
        self,
        client: httpx.AsyncClient,
        *,
        cities: list[str],
        max_pages: int = SERPER_MAX_PAGES,
        num_per_page: int = SERPER_RESULTS_PER_PAGE,
    ) -> list[dict[str, Any]]:
        """Multi-page Serper full-text search (no intitle: restriction) + full page body fetch."""
        cur_settings = get_settings()
        if not cur_settings.serper_api_key:
            return []

        yr = now_ist().year
        hub_cities = cities or list(_DEFAULT_INDIA_HUB_CITIES)
        queries: list[tuple[str, str]] = []
        for city in hub_cities[:8]:
            queries.append((city, f'("walk-in interview" OR "walkin drive" OR "walk-in") "{city}" {yr}'))
            queries.append(
                (
                    city,
                    f'("walk-in" OR "walkin") "{city}" ("venue" OR "interview date") {yr} '
                    "(site:naukri.com OR site:apna.co OR site:quikr.com/jobs OR "
                    "site:simplyhired.co.in OR site:foundit.in OR site:timesjobs.com OR \"careers\")",
                )
            )

        sem = asyncio.Semaphore(4)
        discovered_hits: dict[str, dict[str, Any]] = {}

        async def _query_serper_pages(city_hint: str, q_str: str) -> None:
            for page_num in range(1, max_pages + 1):
                async with sem:
                    try:
                        r = await client.post(
                            "https://google.serper.dev/search",
                            headers={
                                "X-API-KEY": cur_settings.serper_api_key,
                                "Content-Type": "application/json",
                            },
                            json={
                                "q": q_str,
                                "gl": "in",
                                "num": num_per_page,
                                "page": page_num,
                                "tbs": "qdr:w",
                            },
                            timeout=httpx.Timeout(12.0, connect=5.0),
                        )
                        self._status["pages_paginated"] = int(self._status.get("pages_paginated") or 0) + 1
                        if r.status_code != 200:
                            break
                        organic = r.json().get("organic") or []
                    except Exception as exc:
                        logger.debug("Serper page %d skipped (%s): %s", page_num, city_hint, exc)
                        break

                if not organic:
                    break
                for item in organic:
                    link = str(item.get("link") or "").strip()
                    if not link or is_blocked_walkin_url(link) or link in discovered_hits:
                        continue
                    discovered_hits[link] = {
                        "url": link,
                        "title": str(item.get("title") or "").strip(),
                        "snippet": str(item.get("snippet") or "").strip(),
                        "published_at": item.get("date"),
                        "city_hint": city_hint,
                    }
                if len(organic) < 10:
                    break

        await asyncio.gather(*(_query_serper_pages(c, q) for c, q in queries))

        out: list[dict[str, Any]] = []

        async def _fetch_body(hit: dict[str, Any]) -> None:
            url = str(hit["url"])
            dom = extract_domain(url) or "unknown"
            async with sem:
                res = await self.adaptive_fetch_url(client, url, allow_browser_escalation=True)
            self._status["full_descriptions_read"] = int(
                self._status.get("full_descriptions_read") or 0
            ) + 1
            self.upsert_discovered_website_telemetry(
                domain=dom,
                sample_url=url,
                source_type="serper_full_body",
                tier_used=res.tier_used,
                status=res.status,
            )

            if res.status == "active":
                if res.next_data_json and "apna.co" in dom:
                    apna_items = self._extract_apna_next_data_items(res.next_data_json, res.url)
                    if apna_items:
                        out.extend(apna_items)
                        return
                card_items = self._extract_html_listing_cards(res.html, res.url, dom)
                if card_items:
                    for c_it in card_items:
                        c_it.setdefault("city_hint", hit.get("city_hint"))
                        if hit.get("published_at") and not c_it.get("published_at"):
                            c_it["published_at"] = hit["published_at"]
                    out.extend(card_items)
                    return
                combined = "\n".join(
                    p
                    for p in (
                        hit.get("title") or "",
                        hit.get("snippet") or "",
                        res.clean_text[:7000],
                    )
                    if p
                )
                if _WALKIN_BODY_INDICATOR_RE.search(combined):
                    out.append(
                        {
                            "text": combined,
                            "url": res.url,
                            "title_hint": hit.get("title") or None,
                            "published_at": hit.get("published_at"),
                            "city_hint": hit.get("city_hint"),
                            "domain": dom,
                        }
                    )
            else:
                snippet_combined = f"{hit.get('title') or ''}\n{hit.get('snippet') or ''}".strip()
                if snippet_combined and _WALKIN_BODY_INDICATOR_RE.search(snippet_combined):
                    out.append(
                        {
                            "text": snippet_combined,
                            "url": url,
                            "title_hint": hit.get("title") or None,
                            "published_at": hit.get("published_at"),
                            "city_hint": hit.get("city_hint"),
                            "domain": dom,
                        }
                    )

        await asyncio.gather(*(_fetch_body(hit) for hit in list(discovered_hits.values())[:240]))
        return out

    @staticmethod
    def _extract_html_listing_cards(html: str, page_url: str, domain: str) -> list[dict[str, Any]]:
        """Split multi-job listing pages (SimplyHired, Apna, regional boards) into individual cards."""
        if not html:
            return []
        soup = BeautifulSoup(html, "html.parser")
        items: list[dict[str, Any]] = []
        seen_txt: set[str] = set()
        for card in soup.select("article, li[class*='job'], div[class*='job'], div[data-testid*='job']")[:30]:
            txt = re.sub(r"\s+", " ", card.get_text("\n", strip=True)).strip()
            if len(txt) < 50 or len(txt) > 2500:
                continue
            if "walk" not in txt.lower() and "hiring drive" not in txt.lower():
                continue
            fp = txt[:120].lower()
            if fp in seen_txt:
                continue
            seen_txt.add(fp)
            link_el = card.select_one("a[href]")
            href = str(link_el.get("href") or "").strip() if link_el else ""
            if href.startswith("/"):
                parsed_p = urlparse(page_url)
                href = f"{parsed_p.scheme}://{parsed_p.netloc}{href}"
            items.append(
                {
                    "text": card.get_text("\n", strip=True)[:2400],
                    "url": href if href.startswith("http") else page_url,
                    "domain": domain,
                }
            )
        return items

    @staticmethod
    def _extract_apna_next_data_items(
        next_data: dict[str, Any] | None,
        source_url: str,
    ) -> list[dict[str, Any]]:
        """Extract structured walk-in job items from Apna __NEXT_DATA__ JSON."""
        if not isinstance(next_data, dict):
            return []
        found: list[dict[str, Any]] = []

        def _walk(node: Any) -> None:
            if isinstance(node, dict):
                title = node.get("title") or node.get("job_title") or node.get("role")
                comp = node.get("company_name") or (
                    node.get("company", {}).get("name") if isinstance(node.get("company"), dict) else None
                )
                if isinstance(title, str) and isinstance(comp, str) and len(title.strip()) >= 5:
                    city = node.get("city") or node.get("location") or ""
                    addr = node.get("address") or node.get("interview_address") or node.get("venue") or ""
                    desc = strip_html(str(node.get("description") or node.get("highlights") or ""))
                    pub = node.get("published_at") or node.get("created_at") or None
                    combined = "\n".join(
                        p for p in (
                            f"Company: {comp.strip()}",
                            f"Role: {title.strip()}",
                            f"Venue: {addr or city}".strip(),
                            desc[:1800],
                        ) if p
                    )
                    if "walk" in combined.lower() or "hiring drive" in combined.lower():
                        found.append(
                            {
                                "text": combined,
                                "url": str(node.get("url") or source_url),
                                "company_hint": comp.strip(),
                                "title_hint": title.strip(),
                                "published_at": str(pub) if pub else None,
                                "domain": "apna.co",
                            }
                        )
                for v in node.values():
                    _walk(v)
            elif isinstance(node, list):
                for item in node:
                    _walk(item)

        _walk(next_data)
        return found[:40]

    async def _structured_extract_from_text(
        self,
        *,
        region: str,
        source_notes: str,
        source_urls: list[str],
        ist_today: date,
    ) -> list[WalkinExtractionSchema]:
        cur_settings = get_settings()
        if not cur_settings.gemini_api_key or not source_notes.strip():
            return []
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return []

        prompt = (
            f"Today's IST date is {ist_today.isoformat()} ({ist_today.strftime('%d %B %Y')}).\n"
            f"Region / Source: {region}\n\n"
            "Extract ONLY real, upcoming in-person walk-in interview drives in India.\n"
            "STRICT ZERO-FABRICATION RULES:\n"
            "1. Only include drives with explicit calendar date >= today IST (or active upcoming weekday schedule explicitly stated). NEVER invent fake Saturday/tomorrow dates or include past dates (< today).\n"
            "2. company_name MUST be the real hiring company (NEVER 'Hiring Employer', 'Confidential', 'Unknown', 'LinkedIn', 'Naukri').\n"
            "3. title MUST be clean (6-110 chars, not truncated fragments like 's: ...' or labels like 'Interview Venue:').\n"
            "4. walkin_venue MUST contain a concrete physical address/locality AND Indian city name; walkin_city MUST match the city named inside walkin_venue.\n"
            "5. Reject remote, WFH, or virtual interviews.\n\n"
            f"CONTENT:\n{source_notes[:7000]}\n\n"
            f"SOURCE URLS:\n" + ("\n".join(source_urls[:15]) if source_urls else "None")
        )

        def _invoke() -> list[WalkinExtractionSchema]:
            client = genai.Client(api_key=cur_settings.gemini_api_key)
            resp = client.models.generate_content(
                model=cur_settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=WalkinBatchExtraction,
                    temperature=0.0,
                ),
            )
            if not resp.text:
                return []
            return WalkinBatchExtraction.model_validate_json(resp.text).drives

        try:
            return await asyncio.to_thread(_invoke)
        except Exception as exc:
            logger.debug("Structured walk-in extraction skipped for %s: %s", region, exc)
            return []

    @staticmethod
    def validate_extracted_walkin(
        item: WalkinExtractionSchema,
        *,
        reference_date: date | None = None,
    ) -> ValidatedWalkinDecision:
        """Apply strict zero-fabrication validation & assign two-tier review_status."""
        today = reference_date or today_ist()

        snippet_text = (item.raw_snippet or "").strip()
        snippet_dates = extract_explicit_dates_from_text(snippet_text, reference_date=today)
        if snippet_dates and all(d < today for d in snippet_dates):
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="expired",
                rejection_reason=f"Explicit past date in snippet ({snippet_dates[0].isoformat()} < {today.isoformat()}).",
            )

        parsed_date = parse_walkin_date_value(item.walkin_date_iso, reference_date=today)
        if parsed_date is None and snippet_dates:
            upcoming = [d for d in snippet_dates if d >= today]
            parsed_date = upcoming[0] if upcoming else None

        if parsed_date is None:
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="expired",
                rejection_reason="Missing explicit upcoming IST drive date.",
            )
        if parsed_date < today or parsed_date > today + timedelta(days=45):
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="expired",
                rejection_reason=f"Walk-in date {parsed_date.isoformat()} outside [today, +45d].",
            )

        comp_clean = re.sub(r"\s+", " ", (item.company_name or "")).strip()
        comp_ok, comp_err = is_valid_walkin_company(comp_clean)
        if not comp_ok:
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason=comp_err or "Invalid company name.",
            )

        title_clean = re.sub(r"\s+", " ", (item.title or "")).strip()
        title_ok, title_err = is_valid_walkin_title(title_clean)
        if not title_ok:
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason=title_err or "Invalid walk-in title.",
            )

        if is_virtual_or_remote_walkin(
            title=title_clean,
            raw_text=snippet_text,
            walkin_venue=item.walkin_venue,
        ):
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason="Virtual/Remote interviews are excluded from physical walk-ins.",
            )

        venue_clean = re.sub(r"\s+", " ", (item.walkin_venue or "")).strip(" ,;")
        venue_body = re.sub(
            r"^(?:location|venue|address)\s*[:\-]\s*", "", venue_clean, flags=re.I
        ).strip()
        if (
            len(venue_body) < 6
            or venue_clean == FALLBACK_PHYSICAL_VENUE
            or venue_clean.endswith("-")
            or _INVALID_VENUE_VALUE_RE.search(venue_clean)
        ):
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason="Missing or invalid physical venue.",
            )

        venue_cities = extract_cities_from_venue(venue_clean)
        if not venue_cities:
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason="Walk-in venue must explicitly name an Indian city.",
            )

        raw_city = (item.walkin_city or "").strip()
        canonical_city = _LOCAL_CITY_ALIASES.get(raw_city.lower(), raw_city)
        if canonical_city and canonical_city not in venue_cities:
            return ValidatedWalkinDecision(
                accepted=False,
                rejection_bucket="invalid",
                rejection_reason=(
                    f"City '{canonical_city}' does not match venue city ({', '.join(venue_cities)})."
                ),
            )
        final_city = canonical_city if canonical_city in venue_cities else venue_cities[0]

        has_exp_digits = bool(item.experience_text and re.search(r"\d", item.experience_text))
        exp_desc = item.experience_text.strip() if has_exp_digits and item.experience_text else "\n".join(
            p for p in (item.experience_text or "", snippet_text) if p
        )
        parsed_exp = extract_experience_range(
            title=title_clean,
            description=exp_desc,
            raw_metadata=(
                {"min_experience_years": item.min_experience_years}
                if item.min_experience_years is not None
                else None
            ),
        )
        single_min = int(parsed_exp.min_experience_years or 0)
        exp_label = f"{single_min}+ yrs"

        review_status = "approved" if len(venue_body) >= 15 else "pending_review"

        docs = [d.strip() for d in (item.documents_required or []) if d and d.strip()]
        if not docs:
            docs = list(DEFAULT_WALKIN_DOCUMENTS)

        slot = (item.walkin_time_slot or "").strip() or DEFAULT_TIME_SLOT
        category = classify_walkin_category(title_clean, snippet_text)

        return ValidatedWalkinDecision(
            accepted=True,
            review_status=review_status,
            parsed_drive=ParsedWalkinDrive(
                company_name=comp_clean[:120],
                title=title_clean[:110],
                category=category,
                min_experience_years=single_min,
                max_experience_years=None,
                experience_label=exp_label,
                walkin_date=parsed_date,
                walkin_time_slot=slot[:120],
                walkin_venue=venue_clean[:1000],
                walkin_city=final_city[:100],
                walkin_poc_details=(item.walkin_poc_details or "").strip()[:255] or None,
                walkin_documents_required=docs[:8],
                source_url=(item.source_url or "").strip()[:500] or None,
            ),
        )

    async def extract_and_validate(
        self,
        findings: list[GroundedSearchResult],
    ) -> list[tuple[WalkinExtractionSchema, ValidatedWalkinDecision, str]]:
        ist_today = today_ist()
        sem = asyncio.Semaphore(AGENT_DISCOVERY_CONCURRENCY)

        async def _run_extract(f: GroundedSearchResult) -> list[WalkinExtractionSchema]:
            async with sem:
                return await self._structured_extract_from_text(
                    region=f.region,
                    source_notes=f.summary_text,
                    source_urls=[f"{s.title}: {s.uri}" for s in f.sources if s.uri],
                    ist_today=ist_today,
                )

        extracted_lists = await asyncio.gather(*(_run_extract(f) for f in findings))
        results: list[tuple[WalkinExtractionSchema, ValidatedWalkinDecision, str]] = []
        for items in extracted_lists:
            for item in items:
                dom = extract_domain(item.source_url) or "grounded_synthesis"
                decision = self.validate_extracted_walkin(item, reference_date=ist_today)
                results.append((item, decision, dom))
        return results

    async def _structured_extract_batch(
        self,
        raw_items: list[dict[str, Any]],
        *,
        ist_today: date,
        canonical_city_filter: str | None = None,
        chunk_size: int = GEMINI_BATCH_SIZE,
    ) -> tuple[list[tuple[WalkinExtractionSchema, ValidatedWalkinDecision, str]], int]:
        """Extract walk-in drives in batched chunks (8-10 items/call) with regex fallback.

        Runs ``extract_walkins_from_full_body`` across every full-body item for
        multi-role expansion and guaranteed deterministic extraction, and enriches
        complex unstructured posts in batched Gemini calls when ``GEMINI_API_KEY``
        is configured (tripping a circuit breaker on ``429``/``503``).
        """
        cur_settings = get_settings()
        use_gemini = bool(cur_settings.gemini_api_key)
        gemini_tripped = False
        genai_mod = None
        types_mod = None
        if use_gemini:
            try:
                from google import genai
                from google.genai import types

                genai_mod = genai
                types_mod = types
            except ImportError:
                use_gemini = False

        triples: list[tuple[WalkinExtractionSchema, ValidatedWalkinDecision, str]] = []
        multi_role_expanded = 0
        sem = asyncio.Semaphore(AGENT_DISCOVERY_CONCURRENCY)

        async def _call_gemini_chunk(chunk: list[dict[str, Any]]) -> list[WalkinExtractionSchema]:
            nonlocal gemini_tripped
            if not (use_gemini and not gemini_tripped and genai_mod and types_mod):
                return []

            blocks: list[str] = []
            for idx, it in enumerate(chunk):
                pub = it.get("published_at") or "unknown"
                url = it.get("url") or "unknown"
                txt = str(it.get("text") or "")[:2000]
                blocks.append(f"[ITEM {idx}] URL={url} | Published={pub}\n{txt}")

            prompt = (
                f"Today's IST date is {ist_today.isoformat()} ({ist_today.strftime('%d %B %Y')}).\n"
                "Inspect the full job descriptions below and extract ONLY real upcoming in-person walk-in drives in India.\n"
                "RULES:\n"
                "1. Accept explicit upcoming IST dates >= today OR ongoing weekday schedules ('Mon-Fri', 'Monday to Saturday') ONLY when Published is within 7 days of today IST.\n"
                "2. Reject remote/WFH/virtual roles, placeholder companies ('Hiring Employer', 'Confidential'), or past dates (< today).\n"
                "3. MULTI-ROLE SPLITTING: If a single post lists multiple open positions (e.g. '1. Mechanical Designer (5-10 yrs), 2. Electrical Engineer (7-12 yrs)'), return a SEPARATE drive object per role sharing the verified venue and date.\n"
                "4. Walk-in venue must name an Indian city; normalize Bangalore->Bengaluru, Gurgaon->Gurugram.\n\n"
                + "\n---\n".join(blocks)
            )

            def _invoke() -> list[WalkinExtractionSchema]:
                client = genai_mod.Client(api_key=cur_settings.gemini_api_key)
                resp = client.models.generate_content(
                    model=cur_settings.gemini_model,
                    contents=prompt,
                    config=types_mod.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=WalkinBatchExtraction,
                        temperature=0.0,
                    ),
                )
                if not resp.text:
                    return []
                return WalkinBatchExtraction.model_validate_json(resp.text).drives

            async with sem:
                try:
                    return await asyncio.to_thread(_invoke)
                except Exception as exc:
                    msg = str(exc)
                    if any(tok in msg for tok in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE")):
                        gemini_tripped = True
                        self.append_log(
                            f"[Batch Extract] Gemini unavailable ({msg[:75]}); completing batch with deterministic full-body parser."
                        )
                    else:
                        logger.debug("Gemini batch chunk failed: %s", exc)
                    return []

        chunks = [raw_items[i : i + chunk_size] for i in range(0, len(raw_items), chunk_size)]
        for chunk in chunks:
            llm_items = await _call_gemini_chunk(chunk) if use_gemini and not gemini_tripped else []
            for sch in llm_items:
                if canonical_city_filter and sch.walkin_city and sch.walkin_city.lower() != canonical_city_filter.lower():
                    continue
                dom = extract_domain(sch.source_url) or "batch_gemini"
                dec = self.validate_extracted_walkin(sch, reference_date=ist_today)
                triples.append((sch, dec, dom))

            # Deterministic full-body extraction + multi-role splitting on every item in chunk
            for it in chunk:
                url = str(it.get("url") or "").strip()
                dom = str(it.get("domain") or extract_domain(url) or "unknown")
                det_items, extra_roles = extract_walkins_from_full_body(
                    it,
                    reference_date=ist_today,
                    canonical_city_filter=canonical_city_filter,
                )
                multi_role_expanded += extra_roles
                for sch in det_items:
                    dec = self.validate_extracted_walkin(sch, reference_date=ist_today)
                    triples.append((sch, dec, dom))

        return triples, multi_role_expanded

    async def run(self, *, city: str | None = None) -> dict[str, Any]:
        async with self._lock:
            scope_label = (city or "").strip() or "all_india"
            if self._status.get("status") != "running":
                self.mark_queued(scope_label)

            started_mono = float(self._status.get("_started_mono") or time.monotonic())
            try:
                # Step 1: Autonomous source discovery (Grounding + seeds)
                findings, discovered_urls, grounding_unavailable = (
                    await self.discover_sources_via_grounding(city=city)
                )

                clean_city = (city or "").strip()
                canonical_filter = (
                    _LOCAL_CITY_ALIASES.get(clean_city.lower(), clean_city)
                    if clean_city and clean_city.lower() not in ("all", "all_india", "all cities")
                    else None
                )
                target_cities = (
                    [canonical_filter]
                    if canonical_filter
                    else ["Bengaluru", "Hyderabad", "Pune", "Chennai", "Gurugram", "Noida", "Mumbai", "Kolkata"]
                )

                # Step 2: 3-tier Adaptive Crawling across discovered sources + LinkedIn Guest API + open feeds
                self.append_log("Step 2: Running 3-tier adaptive crawler (httpx -> Playwright JS -> Grounded fallback)...")
                raw_items: list[dict[str, Any]] = []
                blocked_domains: list[str] = []

                async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=True) as client:
                    # 2a. Tier 1 LinkedIn Public Guest API
                    li_items = await self._fetch_linkedin_guest_walkins(client, cities=target_cities)
                    raw_items.extend(li_items)
                    self.append_log(f"[Tier 1 • linkedin.com] Fetched {len(li_items)} recent guest walk-in cards.")

                    # 2b. Adaptive crawl discovered & seed URLs
                    crawl_targets = [
                        info for dom, info in discovered_urls.items() if dom != "linkedin.com"
                    ][:14]

                    async def _crawl_one(info: dict[str, str]) -> tuple[dict[str, str], AdaptiveFetchResult]:
                        res = await self.adaptive_fetch_url(
                            client,
                            info["sample_url"],
                            allow_browser_escalation=True,
                        )
                        return info, res

                    crawled = await asyncio.gather(*(_crawl_one(i) for i in crawl_targets))
                    for info, res in crawled:
                        dom = info["domain"]
                        self.upsert_discovered_website_telemetry(
                            domain=dom,
                            sample_url=info["sample_url"],
                            source_type=info["source_type"],
                            tier_used=res.tier_used,
                            status=res.status,
                        )
                        if res.status == "blocked" or res.tier_used == "tier3_grounded_fallback":
                            blocked_domains.append(dom)
                            if res.error:
                                self.append_log(f"[{dom}] -> {res.tier_used}: {res.error[:110]}")
                            continue

                        if res.next_data_json and "apna.co" in dom:
                            apna_items = self._extract_apna_next_data_items(
                                res.next_data_json, res.url
                            )
                            raw_items.extend(apna_items)
                            self.append_log(
                                f"[{res.tier_used} • {dom}] Extracted {len(apna_items)} __NEXT_DATA__ candidates."
                            )
                        elif res.clean_text:
                            card_items = self._extract_html_listing_cards(res.html, res.url, dom)
                            if card_items:
                                raw_items.extend(card_items)
                                self.append_log(
                                    f"[{res.tier_used} • {dom}] Split {len(card_items)} walk-in cards ({len(res.clean_text)} chars)."
                                )
                            else:
                                raw_items.append(
                                    {
                                        "text": res.clean_text[:5000],
                                        "url": res.url,
                                        "domain": dom,
                                    }
                                )
                                self.append_log(
                                    f"[{res.tier_used} • {dom}] Crawled {len(res.clean_text)} chars."
                                )

                    # 2c. Multi-page Serper full-body crawler + high-yield open walk-in aggregators
                    scout = WalkinScoutService()
                    sem = asyncio.Semaphore(8)
                    serper_full_items, *extra_batches = await asyncio.gather(
                        self._fetch_serper_full_body_matrix(client, cities=target_cities),
                        scout._fetch_multi_city_rss_matrix(client, sem),
                        scout._fetch_freshersworld_walkins(client, sem),
                        scout._fetch_shine_walkins(client, sem),
                        scout._fetch_jsearch_matrix(client, sem),
                        scout._fetch_adzuna_walkins(client, sem),
                        return_exceptions=True,
                    )
                    if isinstance(serper_full_items, list):
                        raw_items.extend(serper_full_items)
                        if serper_full_items:
                            self.append_log(
                                f"[Serper Full-Body] Crawled {len(serper_full_items)} full pages across India."
                            )
                    for batch in extra_batches:
                        if isinstance(batch, list):
                            for it in batch:
                                u = str(it.get("url") or "")
                                dom = extract_domain(u) or "open_aggregator"
                                if dom and dom not in ("open_aggregator", "bing.com"):
                                    self.upsert_discovered_website_telemetry(
                                        domain=dom,
                                        sample_url=u,
                                        source_type="seed_portal",
                                        tier_used="tier1_httpx",
                                        status="active",
                                    )
                                it["domain"] = dom
                                raw_items.append(it)

                # Step 3: Batch full-body extraction, multi-role splitting & zero-fabrication validation
                ist_today = today_ist()
                validated_triples: list[tuple[WalkinExtractionSchema, ValidatedWalkinDecision, str]] = []

                if findings and not grounding_unavailable:
                    validated_triples.extend(await self.extract_and_validate(findings))

                deduped_raw_items: list[dict[str, Any]] = []
                seen_raw: set[str] = set()
                for item in raw_items[:2000]:
                    text = str(item.get("text") or "").strip()
                    if not text:
                        continue
                    url = str(item.get("url") or "").strip()
                    fp = f"{url}|{text[:160]}".lower()
                    if fp in seen_raw:
                        continue
                    seen_raw.add(fp)
                    deduped_raw_items.append(item)

                batch_triples, multi_role_expanded = await self._structured_extract_batch(
                    deduped_raw_items,
                    ist_today=ist_today,
                    canonical_city_filter=canonical_filter,
                )
                validated_triples.extend(batch_triples)
                self._status["multi_role_drives_expanded"] = multi_role_expanded

                auto_pub = 0
                pending_rev = 0
                rej_exp = 0
                rej_inv = 0
                seen_keys: set[tuple[str, str, str]] = set()
                drives_by_domain: dict[str, int] = {}

                async with AsyncSessionLocal() as session:
                    for raw_item, decision, dom in validated_triples:
                        if not decision.accepted or decision.parsed_drive is None:
                            if decision.rejection_bucket == "expired":
                                rej_exp += 1
                            else:
                                rej_inv += 1
                            continue

                        parsed = decision.parsed_drive
                        assert parsed.walkin_date is not None
                        dedupe_key = (
                            parsed.company_name.lower(),
                            parsed.title.lower(),
                            parsed.walkin_date.isoformat(),
                        )
                        if dedupe_key in seen_keys:
                            continue
                        seen_keys.add(dedupe_key)

                        company = await ensure_company(session, parsed.company_name)
                        ext_id = (
                            f"walkin-{company.slug}-{parsed.walkin_date.isoformat()}-"
                            f"{hashlib.sha1(parsed.title.encode('utf-8')).hexdigest()[:8]}"
                        )[:128]
                        apply_url, clean_src = sanitize_walkin_urls(
                            parsed.source_url,
                            company_name=company.name,
                            title=parsed.title,
                            city=parsed.walkin_city,
                            career_portal_url=company.career_portal_url,
                            raw_text=raw_item.raw_snippet,
                        )
                        desc_text = "\n".join(
                            p
                            for p in (
                                raw_item.raw_snippet.strip(),
                                f"Walk-in Venue: {parsed.walkin_venue}",
                                f"Date: {parsed.walkin_date.isoformat()} | Time: {parsed.walkin_time_slot}",
                            )
                            if p
                        )[:6000]

                        await normalize_and_upsert_job(
                            session,
                            RawJobPosting(
                                external_job_id=ext_id,
                                company_name=company.name,
                                title=parsed.title,
                                description=desc_text,
                                locations=[f"{parsed.walkin_city}, India"],
                                workplace_type="On-site",
                                raw_experience_text=parsed.experience_label,
                                raw_metadata={
                                    "experience_min_years": parsed.min_experience_years,
                                    "experience_max_years": None,
                                    "experience_range": parsed.experience_label,
                                    "agent_source": self.agent_name,
                                },
                                skills_hint=raw_item.skills[:8],
                                apply_url=apply_url,
                                posted_at=datetime.now(timezone.utc).isoformat(),
                                is_walkin=True,
                                walkin_date=parsed.walkin_date,
                                walkin_time_slot=parsed.walkin_time_slot,
                                walkin_venue=parsed.walkin_venue,
                                walkin_city=parsed.walkin_city,
                                walkin_documents_required=parsed.walkin_documents_required,
                                walkin_poc_details=parsed.walkin_poc_details,
                                walkin_category=parsed.category,
                                source_post_url=clean_src,
                                review_status=decision.review_status,
                            ),
                            company=company,
                            source_type="synced_portal",
                            review_status_override=decision.review_status,
                            commit=False,
                        )
                        drives_by_domain[dom] = drives_by_domain.get(dom, 0) + 1
                        if decision.review_status == "approved":
                            auto_pub += 1
                        else:
                            pending_rev += 1

                    # Persist discovered websites into scout_discovered_sources
                    for entry in list(self._status.get("discovered_websites") or []):
                        dom = str(entry.get("domain") or "")
                        found_cnt = drives_by_domain.get(dom, 0)
                        if found_cnt > 0:
                            entry["drives_found"] = int(entry.get("drives_found") or 0) + found_cnt
                        await self.persist_discovered_source(
                            session,
                            domain=dom,
                            sample_url=str(entry.get("sample_url") or f"https://{dom}"),
                            source_type=str(entry.get("source_type") or "grounded_discovery"),
                            status=str(entry.get("status") or "active"),
                            drives_found_delta=found_cnt,
                        )

                    await session.commit()

                elapsed = round(max(0.0, time.monotonic() - started_mono), 1)
                self._status.update(
                    {
                        "status": "completed",
                        "auto_published_count": auto_pub,
                        "pending_review_count": pending_rev,
                        "rejected_expired_count": rej_exp,
                        "rejected_invalid_count": rej_inv,
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                        "elapsed_seconds": elapsed,
                    }
                )
                self._status.pop("_started_mono", None)
                self.append_log(
                    f"Completed in {elapsed}s across {len(self._status.get('discovered_websites') or [])} sites "
                    f"({self._status.get('pages_paginated', 0)} pages, {self._status.get('full_descriptions_read', 0)} full descriptions, "
                    f"+{multi_role_expanded} multi-role expanded): "
                    f"{auto_pub} auto-published, {pending_rev} queued for Admin Review, "
                    f"{rej_exp} expired rejected, {rej_inv} invalid rejected."
                )
            except Exception as exc:
                elapsed = round(max(0.0, time.monotonic() - started_mono), 1)
                self._status.update(
                    {
                        "status": "failed",
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                        "elapsed_seconds": elapsed,
                        "last_error": str(exc)[:400],
                    }
                )
                self._status.pop("_started_mono", None)
                self.append_log(f"Agent failed: {str(exc)[:220]}")
                logger.warning("WalkinScoutAgent run failed: %s", exc)

            return self.get_status()


walkin_scout_agent = WalkinScoutAgent()
