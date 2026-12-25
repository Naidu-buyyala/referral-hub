from __future__ import annotations

import asyncio
import json
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import IST_ZONE
from app.db.models import Company, Job
from app.config.companies_registry import COMPANIES_BY_SLUG, CompanyConfig
from app.fetchers.diagnostics import (
    classify_diagnostic_code,
    host_throttle,
    is_host_cooling_down,
    mark_host_rate_limited,
)
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.location_filter import is_india_location
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import RawJobPosting
from app.services.job_ingestion_service import (
    is_stale_posting,
    normalize_raw_job,
    parse_posted_at,
)
from app.services.sla_service import refund_open_requests_for_closed_jobs

ATS_SUPPORTED_TYPES = frozenset(
    {"greenhouse", "lever", "smartrecruiters", "ashby", "workable", "workday", "amazon", "zwayam", "zohorecruit", "recruitee", "rippling", "bamboohr", "successfactors", "manatal", "gem", "recruiterbox", "pinpoint", "teamtailor", "personio", "atlassian", "manual"}
)

_LOCALE_SEGMENT_RE = re.compile(r"^[a-z]{2}(?:-[A-Za-z]{2})?$")
# Allow up to 20s per-company HTTP read timeout so large boards (Bosch, Visa, ZohoRecruit) succeed reliably
_HTTP_TIMEOUT = httpx.Timeout(20.0, connect=6.0)
_DEFAULT_CONCURRENCY = 5


@dataclass(frozen=True, slots=True)
class AdapterFetchOutcome:
    postings: list[RawJobPosting]
    total_global: int
    india_matched: int
    endpoint_url: str


@dataclass(frozen=True, slots=True)
class CompanySyncResult:
    company: Company
    ats_type: str
    ats_slug: str | None
    jobs_fetched: int
    total_global: int
    india_matched: int
    date_kept: int
    jobs_added: int
    jobs_updated: int
    jobs_closed: int
    active_jobs_count: int
    last_synced_at: datetime
    last_sync_status: str
    last_sync_message: str


def format_ats_http_error(exc: BaseException, fallback_url: str = "") -> str:
    """Produce a real diagnostic message with canonical code for HTTP, TLS/DNS, and timeout failures."""
    code_tag = classify_diagnostic_code(exc)
    if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError)):
        return f"Timeout after 10s [{code_tag}]"
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        url_str = str(exc.request.url) if exc.request else (fallback_url or "portal")
        if code == 404:
            return f"HTTP 404 from {url_str} — verify ats_slug [{code_tag}]"
        if code == 403:
            return f"HTTP 403 from {url_str} — blocked by portal [{code_tag}]"
        if code == 429:
            return f"HTTP 429 from {url_str} — rate limited [{code_tag}]"
        return f"HTTP {code} from {url_str} [{code_tag}]"
    if isinstance(exc, httpx.RequestError):
        url_str = str(exc.request.url) if getattr(exc, "request", None) else (fallback_url or "portal")
        return f"Connection error for {url_str}: {str(exc)[:140]} [{code_tag}]"
    return f"{type(exc).__name__}: {str(exc)[:220]} [{code_tag}]"


def _clean_slug_segment(value: str | None) -> str:
    return (value or "").strip().strip("/").split("?")[0].split("#")[0]


def detect_ats_from_url(
    careers_url: str,
    *,
    ats_type_override: str | None = None,
    ats_slug_override: str | None = None,
) -> tuple[str, str]:
    """Infer `(ats_type, ats_slug)` from a company's career portal / ATS URL."""
    raw_url = (careers_url or "").strip()
    override_type = (ats_type_override or "").strip().lower()
    if override_type == "auto":
        override_type = ""
    override_slug = _clean_slug_segment(ats_slug_override)

    detected_type = "manual"
    detected_slug = ""

    if raw_url:
        parsed = urlparse(raw_url if "://" in raw_url else f"https://{raw_url}")
        host = (parsed.netloc or "").lower()
        path_parts = [p for p in parsed.path.split("/") if p]
        query = parse_qs(parsed.query)

        if "greenhouse.io" in host:
            detected_type = "greenhouse"
            for_param = (query.get("for") or [""])[0].strip()
            if for_param:
                detected_slug = for_param
            elif path_parts and path_parts[0] not in {"embed", "v1", "boards"}:
                detected_slug = path_parts[0]
        elif "lever.co" in host:
            detected_type = "lever"
            if path_parts:
                detected_slug = path_parts[0]
        elif "smartrecruiters.com" in host:
            detected_type = "smartrecruiters"
            if path_parts:
                if path_parts[0].lower() == "companies" and len(path_parts) >= 2:
                    detected_slug = path_parts[1]
                else:
                    detected_slug = path_parts[0]
        elif "ashbyhq.com" in host:
            detected_type = "ashby"
            if path_parts:
                detected_slug = path_parts[0]
        elif "myworkdayjobs.com" in host:
            detected_type = "workday"
            host_parts = host.split(".")
            tenant = host_parts[0] if host_parts else ""
            site_parts = [p for p in path_parts if not _LOCALE_SEGMENT_RE.match(p)]
            site = site_parts[0] if site_parts else ""
            if tenant and site:
                detected_slug = f"{tenant}/{site}"
            elif tenant:
                detected_slug = tenant
        elif "amazon.jobs" in host:
            detected_type = "amazon"
            detected_slug = "amazon"
        elif "oraclecloud.com" in host and "/sites/" in parsed.path:
            detected_type = "oracle_hcm"
            try:
                site_seg = parsed.path.split("/sites/", 1)[1].split("/", 1)[0].strip()
            except Exception:
                site_seg = "CX_1"
            if host and site_seg:
                detected_slug = f"{host}|{site_seg}"

    final_type = override_type or detected_type
    final_slug = override_slug or detected_slug
    if final_type == "amazon" and not final_slug:
        final_slug = "amazon"
    return final_type, final_slug


def _parse_workday_coordinates(
    ats_slug: str,
    careers_url: str | None = None,
) -> tuple[str, str, str]:
    """Resolve `(host, tenant, site)` for a Workday job board."""
    clean_slug = (ats_slug or "").strip().strip("/")
    host = ""
    tenant = ""
    site = ""

    if careers_url and "myworkdayjobs.com" in careers_url.lower():
        parsed = urlparse(careers_url if "://" in careers_url else f"https://{careers_url}")
        host = (parsed.netloc or "").lower()
        path_parts = [
            p for p in parsed.path.split("/") if p and not _LOCALE_SEGMENT_RE.match(p)
        ]
        if host:
            tenant = host.split(".")[0]
        if path_parts:
            site = path_parts[0]

    if "/" in clean_slug:
        left, right = clean_slug.split("/", 1)
        if "." in left and "myworkdayjobs.com" not in left:
            t_part, wd_part = left.split(".", 1)
            tenant = t_part.strip()
            host = f"{tenant}.{wd_part.strip()}.myworkdayjobs.com"
        elif left:
            tenant = left.strip()
        if right:
            site = right.strip().split("/")[0]

    if not host and tenant:
        host = f"{tenant}.wd5.myworkdayjobs.com"

    if not host or not tenant or not site:
        raise ValueError(
            "Workday ATS slug must identify tenant/site (e.g. 'cisco/Cisco_Careers' or a myworkdayjobs.com URL)."
        )
    return host, tenant, site


async def _fetch_greenhouse_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
) -> AdapterFetchOutcome:
    url = f"https://boards-api.greenhouse.io/v1/boards/{ats_slug}/jobs?content=true"
    resp = await request_with_retry(
        client, "GET", url, headers=DEFAULT_HEADERS, max_retries=1, timeout=_HTTP_TIMEOUT
    )
    payload = resp.json() or {}
    raw_jobs = payload.get("jobs") or []
    total_global = len(raw_jobs)

    postings: list[RawJobPosting] = []
    for item in raw_jobs:
        title = str(item.get("title") or "").strip()
        ext_id = str(item.get("id") or "").strip()
        if not title or not ext_id:
            continue

        raw_loc = str((item.get("location") or {}).get("name") or "").strip()
        office_locs = [
            str(off.get("location") or off.get("name") or "").strip()
            for off in (item.get("offices") or [])
            if isinstance(off, dict)
        ]
        candidate_locs = [loc for loc in [raw_loc, *office_locs] if loc]
        if not any(is_india_location(loc) for loc in candidate_locs):
            continue

        content_text = strip_html(item.get("content"))
        depts = ", ".join(
            str(d.get("name") or "").strip()
            for d in (item.get("departments") or [])
            if isinstance(d, dict) and str(d.get("name") or "").strip()
        )
        description = (
            f"{depts}\n\n{content_text}".strip()
            if depts and content_text
            else (content_text or depts or None)
        )
        locs = normalize_india_locations(candidate_locs, filter_to_india=True)
        workplace = normalize_workplace_type(None, raw_loc, title, (content_text or "")[:400])
        apply_url = str(item.get("absolute_url") or company.career_portal_url or url).strip()
        posted_at = parse_date_to_iso(item.get("updated_at") or item.get("first_published"))

        postings.append(
            RawJobPosting(
                external_job_id=ext_id,
                company_name=company.name,
                title=title,
                description=description[:12000] if description else None,
                locations=locs or ["India"],
                workplace_type=workplace,
                apply_url=apply_url,
                posted_at=posted_at,
                raw_metadata={"departments": depts, "raw_location": raw_loc},
            )
        )
    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_global,
        india_matched=len(postings),
        endpoint_url=url,
    )


async def _fetch_lever_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
) -> AdapterFetchOutcome:
    url = f"https://api.lever.co/v0/postings/{ats_slug}?mode=json"
    resp = await request_with_retry(
        client, "GET", url, headers=DEFAULT_HEADERS, max_retries=1, timeout=_HTTP_TIMEOUT
    )
    raw_jobs = resp.json()
    if not isinstance(raw_jobs, list):
        return AdapterFetchOutcome(postings=[], total_global=0, india_matched=0, endpoint_url=url)

    total_global = len(raw_jobs)
    postings: list[RawJobPosting] = []
    for item in raw_jobs:
        if not isinstance(item, dict):
            continue
        title = str(item.get("text") or "").strip()
        ext_id = str(item.get("id") or "").strip()
        if not title or not ext_id:
            continue

        cats = item.get("categories") or {}
        raw_loc = str(cats.get("location") or "").strip()
        all_locs = [str(l).strip() for l in (cats.get("allLocations") or []) if l]
        candidate_locs = [loc for loc in [raw_loc, *all_locs] if loc]
        if not any(is_india_location(loc) for loc in candidate_locs):
            continue

        desc_plain = str(item.get("descriptionPlain") or strip_html(item.get("description")) or "").strip()
        lists_text = "\n\n".join(
            f"{lst.get('text', '').strip()}\n{strip_html(lst.get('content'))}".strip()
            for lst in (item.get("lists") or [])
            if isinstance(lst, dict)
        )
        full_desc = "\n\n".join(p for p in (desc_plain, lists_text) if p).strip() or None
        locs = normalize_india_locations(candidate_locs, filter_to_india=True)
        workplace = normalize_workplace_type(
            str(item.get("workplaceType") or ""),
            raw_loc,
            title,
            (full_desc or "")[:400],
        )
        apply_url = str(item.get("hostedUrl") or company.career_portal_url or url).strip()
        posted_at = parse_date_to_iso(item.get("createdAt"))

        postings.append(
            RawJobPosting(
                external_job_id=ext_id,
                company_name=company.name,
                title=title,
                description=full_desc[:12000] if full_desc else None,
                locations=locs or ["India"],
                workplace_type=workplace,
                apply_url=apply_url,
                posted_at=posted_at,
                raw_metadata={
                    "team": str(cats.get("team") or cats.get("department") or ""),
                    "commitment": str(cats.get("commitment") or ""),
                },
            )
        )
    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_global,
        india_matched=len(postings),
        endpoint_url=url,
    )


async def _fetch_smartrecruiters_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
    sem: asyncio.Semaphore,
    *,
    limit: int = 500,
    known_external_ids: set[str] | None = None,
    fast_bulk: bool = False,
) -> AdapterFetchOutcome:
    base_url = f"https://api.smartrecruiters.com/v1/companies/{ats_slug}/postings"

    async def _scan(use_country_filter: bool) -> tuple[list[dict[str, Any]], int]:
        matched: list[dict[str, Any]] = []
        scanned = 0
        offset = 0
        page_size = 100
        while len(matched) < limit:
            params: dict[str, str | int] = {"limit": page_size, "offset": offset}
            if use_country_filter:
                params["country"] = "in"
            resp = await request_with_retry(
                client,
                "GET",
                base_url,
                headers=DEFAULT_HEADERS,
                params=params,
                max_retries=0 if fast_bulk else 1,
                timeout=_HTTP_TIMEOUT,
            )
            payload = resp.json() or {}
            content = payload.get("content") or []
            total_found = int(payload.get("totalFound") or len(content))
            if offset == 0:
                scanned = total_found
            if not content:
                break
            for item in content:
                loc_obj = item.get("location") or {}
                city = str(loc_obj.get("city") or "").strip()
                region = str(loc_obj.get("region") or "").strip()
                country = str(loc_obj.get("country") or "").strip()
                full_loc = str(loc_obj.get("fullLocation") or "").strip()
                loc_text = full_loc or ", ".join(p for p in (city, region, country) if p)
                if country.lower() == "in" or is_india_location(loc_text):
                    matched.append(item)
                    if len(matched) >= limit:
                        break
            offset += len(content)
            if offset >= total_found or len(content) < page_size:
                break
            if not use_country_filter and offset >= 500:
                break
        return matched, scanned

    matched_items, total_global = await _scan(use_country_filter=True)
    # In fast_bulk mode, trust SmartRecruiters' native lowercase `country=in` filter
    # instead of re-scanning 500 global postings on non-India boards (causes timeouts).
    if not matched_items and not fast_bulk:
        matched_items, total_global_all = await _scan(use_country_filter=False)
        total_global = max(total_global, total_global_all)

    async def _enrich_detail(item: dict[str, Any]) -> RawJobPosting | None:
        title = str(item.get("name") or "").strip()
        ext_id = str(item.get("id") or "").strip()
        if not title or not ext_id:
            return None

        detail_url = f"{base_url}/{ext_id}"
        description = ""
        apply_url = f"https://jobs.smartrecruiters.com/{ats_slug}/{ext_id}"

        # Delta speedup: skip detail HTTP fetch in fast_bulk mode or for already-active job IDs
        if fast_bulk or (known_external_ids and ext_id in known_external_ids):
            pass
        else:
            async with sem:
                try:
                    detail_resp = await request_with_retry(
                        client,
                        "GET",
                        detail_url,
                        headers=DEFAULT_HEADERS,
                        max_retries=0,
                        timeout=_HTTP_TIMEOUT,
                    )
                    data = detail_resp.json() or {}
                    sections = (data.get("jobAd") or {}).get("sections") or {}
                    parts = [
                        strip_html((sections.get(key) or {}).get("text"))
                        for key in ("jobDescription", "qualifications", "additionalInformation")
                        if isinstance(sections.get(key), dict)
                    ]
                    description = "\n\n".join(p for p in parts if p).strip()
                    posting_url = str(data.get("postingUrl") or data.get("applyUrl") or "").strip()
                    if posting_url.startswith("http"):
                        apply_url = posting_url
                except Exception:
                    description = ""

        loc_obj = item.get("location") or {}
        city = str(loc_obj.get("city") or "").strip()
        region = str(loc_obj.get("region") or "").strip()
        country = str(loc_obj.get("country") or "").strip()
        full_loc = str(loc_obj.get("fullLocation") or "").strip()
        loc_text = full_loc or ", ".join(p for p in (city, region, country) if p)
        locs = normalize_india_locations([loc_text] if loc_text else [], filter_to_india=True)
        workplace = normalize_workplace_type(
            "remote" if loc_obj.get("remote") else None,
            loc_text,
            title,
            description[:400],
        )
        posted_at = parse_date_to_iso(item.get("releasedDate"))

        return RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=title,
            description=description[:12000] if description else None,
            locations=locs or ["India"],
            workplace_type=workplace,
            apply_url=apply_url,
            posted_at=posted_at,
            raw_metadata={"raw_location": loc_text},
        )

    results = await asyncio.gather(*(_enrich_detail(item) for item in matched_items))
    postings = [r for r in results if r is not None]
    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_global,
        india_matched=len(postings),
        endpoint_url=base_url,
    )


async def _fetch_ashby_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
) -> AdapterFetchOutcome:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{ats_slug}?includeCompensation=false"
    resp = await request_with_retry(
        client, "GET", url, headers=DEFAULT_HEADERS, max_retries=1, timeout=_HTTP_TIMEOUT
    )
    payload = resp.json() or {}
    raw_jobs = payload.get("jobs") or []
    total_global = len(raw_jobs)

    postings: list[RawJobPosting] = []
    for item in raw_jobs:
        if item.get("isListed") is False:
            continue
        title = str(item.get("title") or "").strip()
        ext_id = str(item.get("id") or item.get("jobUrl") or "").strip()
        if not title or not ext_id:
            continue

        primary_loc = str(item.get("location") or "").strip()
        secondary_locs = [
            str(loc.get("location") or "").strip()
            for loc in (item.get("secondaryLocations") or [])
            if isinstance(loc, dict)
        ]
        candidate_locs = [loc for loc in [primary_loc, *secondary_locs] if loc]
        is_remote = bool(item.get("isRemote"))
        if is_remote and not candidate_locs:
            candidate_locs = ["Remote"]

        if not any(is_india_location(loc) for loc in candidate_locs):
            continue

        desc = str(
            item.get("descriptionPlain") or strip_html(item.get("descriptionHtml")) or ""
        ).strip()
        dept = str(item.get("department") or item.get("team") or "").strip()
        full_desc = f"{dept}\n\n{desc}".strip() if dept and desc else (desc or dept or None)
        locs = normalize_india_locations(candidate_locs, filter_to_india=True)
        workplace = normalize_workplace_type(
            "remote" if is_remote else str(item.get("workplaceType") or ""),
            primary_loc,
            title,
        )
        apply_url = str(item.get("jobUrl") or item.get("applyUrl") or company.career_portal_url or url).strip()
        posted_at = parse_date_to_iso(item.get("publishedAt") or item.get("updatedAt"))

        postings.append(
            RawJobPosting(
                external_job_id=ext_id,
                company_name=company.name,
                title=title,
                description=full_desc[:12000] if full_desc else None,
                locations=locs or ["India"],
                workplace_type=workplace,
                apply_url=apply_url,
                posted_at=posted_at,
                raw_metadata={"department": dept},
            )
        )
    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_global,
        india_matched=len(postings),
        endpoint_url=url,
    )


async def _fetch_workday_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
    sem: asyncio.Semaphore,
    *,
    limit: int = 200,
    known_external_ids: set[str] | None = None,
    fast_bulk: bool = False,
) -> AdapterFetchOutcome:
    host, tenant, site = _parse_workday_coordinates(ats_slug, company.career_portal_url)
    cooling, remaining = is_host_cooling_down(host)
    if cooling:
        raise RuntimeError(
            f"HTTP 429 cooldown active for {host} ({remaining}s remaining) [rate_limited_429]"
        )
    api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    headers = {
        **DEFAULT_HEADERS,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": f"https://{host}",
        "Referer": f"https://{host}/en-US/{site}",
    }

    matched_items: list[dict[str, Any]] = []
    offset = 0
    page_size = 20
    total_available: int | None = None
    total_scanned = 0

    async with host_throttle(host, max_concurrent=1):
        while len(matched_items) < limit:
            if offset > 0:
                await asyncio.sleep(random.uniform(0.6, 1.4))
            payload = {
                "appliedFacets": {},
                "limit": page_size,
                "offset": offset,
                "searchText": "India",
            }
            try:
                resp = await request_with_retry(
                    client,
                    "POST",
                    api_url,
                    headers=headers,
                    json=payload,
                    max_retries=0 if fast_bulk else 1,
                    timeout=_HTTP_TIMEOUT,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429:
                    mark_host_rate_limited(
                        host,
                        retry_after_header=exc.response.headers.get("retry-after"),
                    )
                    if matched_items:
                        break
                raise
            data = resp.json() or {}
            if total_available is None and data.get("total") is not None:
                total_available = int(data["total"])
            postings_batch = data.get("jobPostings") or []
            total_scanned += len(postings_batch)
            if not postings_batch:
                break

            for item in postings_batch:
                raw_loc = str(item.get("locationsText") or "").strip()
                if raw_loc and "locations" not in raw_loc.lower() and not is_india_location(raw_loc):
                    continue
                matched_items.append(item)
                if len(matched_items) >= limit:
                    break

            offset += len(postings_batch)
            if (total_available is not None and offset >= total_available) or len(postings_batch) < page_size:
                break

    async def _enrich_workday_item(item: dict[str, Any]) -> RawJobPosting | None:
        title = str(item.get("title") or "").strip()
        ext_path = str(item.get("externalPath") or "").strip()
        if not title or not ext_path:
            return None

        bullet_fields = [str(b).strip() for b in (item.get("bulletFields") or []) if b]
        ext_id = bullet_fields[0] if bullet_fields else ext_path.rsplit("/", 1)[-1]
        raw_loc = str(item.get("locationsText") or "").strip()
        apply_url = f"https://{host}/en-US/{site}{ext_path}"
        description = " | ".join(bullet_fields) if bullet_fields else ""
        detail_locs = [raw_loc] if raw_loc else []

        # Delta speedup: skip detail HTTP fetch in fast_bulk mode or for already-active job IDs
        if fast_bulk or (known_external_ids and ext_id in known_external_ids):
            pass
        else:
            async with sem:
                try:
                    detail_url = f"https://{host}/wday/cxs/{tenant}/{site}{ext_path}"
                    detail_resp = await request_with_retry(
                        client,
                        "GET",
                        detail_url,
                        headers=headers,
                        max_retries=0,
                        timeout=_HTTP_TIMEOUT,
                    )
                    detail_data = detail_resp.json() or {}
                    info = detail_data.get("jobPostingInfo") or {}
                    desc_html = info.get("jobDescription") or ""
                    if desc_html:
                        description = strip_html(desc_html)
                    ext_url = str(info.get("externalUrl") or "").strip()
                    if ext_url.startswith("http"):
                        apply_url = ext_url
                    loc_detail = str(info.get("location") or "").strip()
                    additional_locs = [
                        str(x).strip()
                        for x in (info.get("additionalLocations") or [])
                        if isinstance(x, str) and x.strip()
                    ]
                    combined_locs = [l for l in [loc_detail, *additional_locs, raw_loc] if l]
                    if combined_locs:
                        detail_locs = combined_locs
                except Exception:
                    pass

        if detail_locs and not any(is_india_location(loc) for loc in detail_locs):
            return None

        locs = normalize_india_locations(detail_locs, filter_to_india=True)
        workplace = normalize_workplace_type(
            item.get("remoteType"), title, raw_loc, description[:400]
        )
        posted_at = parse_date_to_iso(item.get("postedOn"))

        return RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=title,
            description=description[:12000] if description else None,
            locations=locs or ["India"],
            workplace_type=workplace,
            apply_url=apply_url,
            posted_at=posted_at,
            raw_metadata={"raw_location": raw_loc},
        )

    results = await asyncio.gather(*(_enrich_workday_item(item) for item in matched_items))
    postings = [r for r in results if r is not None]
    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_available if total_available is not None else total_scanned,
        india_matched=len(postings),
        endpoint_url=api_url,
    )


async def _fetch_amazon_jobs(
    client: httpx.AsyncClient,
    company: Company,
    *,
    limit: int = 300,
) -> AdapterFetchOutcome:
    search_url = "https://www.amazon.jobs/en/search.json"
    postings: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    offset = 0
    page_size = min(100, max(1, limit))
    total_hits = 0

    while len(postings) < limit:
        resp = await request_with_retry(
            client,
            "GET",
            search_url,
            params={
                "country": "IND",
                "result_limit": page_size,
                "offset": offset,
                "sort": "recent",
            },
            headers=DEFAULT_HEADERS,
            max_retries=1,
            timeout=_HTTP_TIMEOUT,
        )
        payload = resp.json() or {}
        raw_jobs = payload.get("jobs") or []
        if isinstance(payload.get("hits"), int):
            total_hits = int(payload["hits"])
        elif offset == 0:
            total_hits = len(raw_jobs)
        if not raw_jobs:
            break

        for raw in raw_jobs:
            ext_id = str(raw.get("id_icims") or raw.get("id") or "").strip()
            title = str(raw.get("title") or "").strip()
            if not ext_id or not title or ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            raw_locations: list[str] = []
            workplace_hint: str | None = None
            for loc_entry in raw.get("locations") or []:
                if isinstance(loc_entry, str) and loc_entry.strip().startswith("{"):
                    try:
                        loc_obj = json.loads(loc_entry)
                        if str(loc_obj.get("type", "")).upper() == "VIRTUAL":
                            workplace_hint = "remote"
                        norm_loc = loc_obj.get("normalizedLocation") or loc_obj.get("location")
                        if norm_loc:
                            raw_locations.append(str(norm_loc))
                    except json.JSONDecodeError:
                        raw_locations.append(loc_entry)
                elif isinstance(loc_entry, str):
                    raw_locations.append(loc_entry)

            if not raw_locations:
                fallback_loc = raw.get("normalized_location") or raw.get("location")
                if fallback_loc:
                    raw_locations.append(str(fallback_loc))

            if str(raw.get("city", "")).strip().lower() == "virtual":
                workplace_hint = "remote"

            locs = normalize_india_locations(raw_locations, filter_to_india=True)
            basic_quals = strip_html(raw.get("basic_qualifications"))
            pref_quals = strip_html(raw.get("preferred_qualifications"))
            desc_body = strip_html(raw.get("description") or raw.get("description_short"))
            full_desc = "\n\n".join(
                part
                for part in (
                    desc_body,
                    f"Basic Qualifications\n{basic_quals}" if basic_quals else "",
                    f"Preferred Qualifications\n{pref_quals}" if pref_quals else "",
                )
                if part
            ).strip()

            job_path = str(raw.get("job_path") or f"/en/jobs/{ext_id}")
            apply_url = (
                job_path
                if job_path.startswith("http")
                else f"https://www.amazon.jobs{job_path}"
            )
            workplace = normalize_workplace_type(workplace_hint, title, desc_body[:400])
            posted_at = parse_date_to_iso(raw.get("posted_date"))

            postings.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=company.name,
                    title=title,
                    description=full_desc[:12000] if full_desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"basic_qualifications": basic_quals},
                )
            )
            if len(postings) >= limit:
                break

        offset += len(raw_jobs)
        if len(raw_jobs) < page_size:
            break
        if total_hits and offset >= total_hits:
            break

    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_hits or len(postings),
        india_matched=len(postings),
        endpoint_url=f"{search_url}?country=IND&result_limit=100",
    )


async def _fetch_zwayam_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
    *,
    limit: int = 250,
) -> AdapterFetchOutcome:
    """Fetch India openings from a company's public Zwayam careers API.

    Expects `ats_slug` in `<company_id_b64>|<careers_domain>` format, e.g.
    `MTYzNDQ=|careers.persistent.com`.
    """
    from app.services.job_description_hydrator import clean_html_preserving_formatting

    if "|" in ats_slug:
        company_id_b64, domain = [p.strip() for p in ats_slug.split("|", 1)]
    else:
        company_id_b64 = ats_slug.strip()
        domain = urlparse(company.career_portal_url or "").netloc.strip()
    if not company_id_b64 or not domain:
        raise ValueError(f"Invalid Zwayam ats_slug '{ats_slug}'. Expected '<company_id_b64>|<domain>'.")

    headers = {
        **DEFAULT_HEADERS,
        "Accept": "application/json",
        "Origin": f"https://{domain}",
        "Referer": f"https://{domain}/",
    }
    postings: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    offset = 0
    total_global: int | None = None
    max_pages = max(1, (limit + 8) // 9)

    for _ in range(max_pages):
        filter_cri = {
            "paginationStartNo": offset,
            "selectedCall": "facet",
            "sortCriteria": {"name": "modifiedDate", "isAscending": False},
            "anyOfTheseWords": "",
            "facetSelectionString": {"Location": ["India"]},
        }
        form = {
            "filterCri": (None, json.dumps(filter_cri)),
            "domain": (None, domain),
            "companyId": (None, company_id_b64),
        }
        resp = await request_with_retry(
            client,
            "POST",
            "https://public.zwayam.com/jobs/search",
            headers=headers,
            files=form,
            max_retries=1,
            timeout=_HTTP_TIMEOUT,
        )
        inner = (resp.json() or {}).get("data") or {}
        if total_global is None and inner.get("totalCount") is not None:
            total_global = int(inner["totalCount"])
        batch = inner.get("data") or []
        if not batch:
            break

        for entry in batch:
            src = entry.get("_source") or {}
            title = str(src.get("jobTitle") or "").strip()
            ext_id = str(src.get("jobCode") or src.get("id") or "").strip()
            if not title or not ext_id or ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            raw_loc = str(src.get("location") or "India").strip() or "India"
            min_e = str(src.get("minYrsOfExperience") or "").strip()
            max_e = str(src.get("maxYrsOfExperience") or "").strip()
            raw_exp = None
            if min_e and max_e:
                raw_exp = f"{min_e}-{max_e} yrs"
            elif min_e:
                raw_exp = f"{min_e}+ yrs"

            raw_desc = (
                src.get("mediumDescription")
                or src.get("shortDescription")
                or src.get("mediumDescriptionWithoutHtml")
                or ""
            )
            desc_clean = clean_html_preserving_formatting(str(raw_desc))

            skills_hint: list[str] = []
            for key in ("mandatorySkills", "desiredSkillList"):
                vals = src.get(key)
                if isinstance(vals, list):
                    for s in vals:
                        s_str = str(s).strip()
                        if s_str and s_str not in skills_hint:
                            skills_hint.append(s_str)

            job_url_slug = str(src.get("jobUrl") or "").strip()
            apply_url = (
                f"https://{domain}/jobview/{job_url_slug}"
                if job_url_slug
                else f"https://{domain}/"
            )
            posted_at = parse_date_to_iso(src.get("modifiedDate") or src.get("createdDate"))
            work_mode = str(src.get("workMode") or "").strip() or None
            from app.fetchers.utils import normalize_workplace_type

            postings.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=company.name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=[raw_loc],
                    workplace_type=normalize_workplace_type(work_mode, title, raw_loc, desc_clean[:400]),
                    raw_experience_text=raw_exp,
                    skills_hint=skills_hint[:10],
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )
            if len(postings) >= limit:
                break

        offset += len(batch)
        if len(postings) >= limit or not inner.get("hasMoreData"):
            break

    return AdapterFetchOutcome(
        postings=postings,
        total_global=total_global if total_global is not None else len(postings),
        india_matched=len(postings),
        endpoint_url="https://public.zwayam.com/jobs/search",
    )


async def _fetch_oracle_hcm_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
    *,
    limit: int = 250,
) -> AdapterFetchOutcome:
    """Fetch India jobs via Oracle Cloud HCM public CandidateExperience REST API."""
    from app.fetchers.utils import normalize_workplace_type
    from app.services.job_description_hydrator import clean_html_preserving_formatting

    if "|" in ats_slug:
        host, site = [p.strip() for p in ats_slug.split("|", 1)]
    else:
        parsed = urlparse(company.career_portal_url or "")
        host = (parsed.netloc or "").strip().lower()
        path = parsed.path or ""
        site = path.split("/sites/", 1)[1].split("/", 1)[0].strip() if "/sites/" in path else "CX_1"

    if not host or not site:
        raise ValueError(f"Invalid Oracle Cloud HCM slug/URL for {company.name}: {ats_slug}")

    endpoint = f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    postings: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    total_global = 0
    india_matched = 0
    offset = 0
    page_size = 25

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }

    while len(postings) < limit and offset < 500:
        url = (
            f"{endpoint}"
            f"?onlyData=true&expand=requisitionList.secondaryLocations"
            f"&finder=findReqs;siteNumber={site}"
            f",facetsList=LOCATIONS%3BWORK_LOCATIONS%3BWORKPLACE_TYPES%3BTITLES%3BCATEGORIES%3BORGANIZATIONS%3BPOSTING_DATES%3BFLEX_FIELDS"
            f",limit={page_size},offset={offset},keyword=India"
        )
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("items") or []
        if not items:
            break
        bucket = items[0]
        if offset == 0:
            total_global = int(bucket.get("TotalJobsCount") or 0)
        reqs = bucket.get("requisitionList") or []
        if not reqs:
            break

        for req in reqs:
            ext_id = str(req.get("Id") or "").strip()
            title = str(req.get("Title") or "").strip()
            if not ext_id or not title or ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            locs: list[str] = []
            primary_loc = str(req.get("PrimaryLocation") or "").strip()
            if primary_loc:
                locs.append(primary_loc)
            for sec in req.get("secondaryLocations") or []:
                if isinstance(sec, dict):
                    s_name = str(sec.get("Name") or "").strip()
                    if s_name and s_name not in locs:
                        locs.append(s_name)

            loc_blob = " | ".join(locs) if locs else "India"
            if not is_india_location(loc_blob):
                continue
            india_matched += 1

            raw_desc = (
                req.get("ExternalDescriptionStr")
                or req.get("ShortDescriptionStr")
                or req.get("ExternalQualificationsStr")
                or ""
            )
            desc_clean = clean_html_preserving_formatting(str(raw_desc)) if raw_desc else ""
            workplace = str(req.get("WorkplaceType") or "").strip() or None
            posted_at = parse_date_to_iso(req.get("PostedDate"))
            apply_url = f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{ext_id}"

            postings.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=company.name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=locs or ["India"],
                    workplace_type=normalize_workplace_type(workplace, title, loc_blob, desc_clean[:400]),
                    raw_experience_text=None,
                    skills_hint=[],
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )
            if len(postings) >= limit:
                break

        if not bucket.get("hasMore") and len(reqs) < page_size:
            break
        offset += page_size

    return AdapterFetchOutcome(
        postings=postings,
        total_global=max(total_global, len(postings)),
        india_matched=india_matched,
        endpoint_url=endpoint,
    )


async def _fetch_phenom_jobs(
    client: httpx.AsyncClient,
    company: Company,
    ats_slug: str,
    *,
    limit: int = 250,
) -> AdapterFetchOutcome:
    """Fetch India jobs via Phenom People `/widgets` public JSON API (e.g. ABB)."""
    from app.fetchers.utils import normalize_workplace_type
    from app.services.job_description_hydrator import clean_html_preserving_formatting

    host = (ats_slug or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/", 1)[0]
    if not host:
        parsed = urlparse(company.career_portal_url or "")
        host = (parsed.netloc or "").strip().lower()
    if not host:
        raise ValueError(f"Invalid Phenom host for {company.name}: {ats_slug}")

    endpoint = f"https://{host}/widgets"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Origin": f"https://{host}",
        "Referer": f"https://{host}/global/en/search-results?keywords=india",
    }

    postings: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    total_global = 0
    offset = 0
    page_size = 50

    while len(postings) < limit and offset < 500:
        payload = {
            "lang": "en_global",
            "deviceType": "desktop",
            "country": "global",
            "pageName": "search-results",
            "ddoKey": "refineSearch",
            "sortBy": "",
            "subsearch": "",
            "from": offset,
            "jobs": True,
            "counts": offset == 0,
            "all_fields": ["country", "city", "category"],
            "size": page_size,
            "clearAll": False,
            "jdsource": "facets",
            "isSliderEnable": False,
            "pageId": "page12",
            "siteType": "external",
            "keywords": "",
            "global": True,
            "selected_fields": {"country": ["India"]},
        }
        resp = await client.post(endpoint, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
        rs = data.get("refineSearch") or {}
        if offset == 0:
            total_global = int(rs.get("totalHits") or 0)
        jobs = (rs.get("data") or {}).get("jobs") or []
        if not jobs:
            break

        for j in jobs:
            ext_id = str(j.get("jobId") or j.get("reqId") or "").strip()
            title = str(j.get("title") or "").strip()
            if not ext_id or not title or ext_id in seen_ids:
                continue
            seen_ids.add(ext_id)

            loc = str(j.get("location") or "").strip()
            if not loc:
                parts = [str(j.get(k) or "").strip() for k in ("city", "state", "country")]
                loc = ", ".join(p for p in parts if p) or "India"
            if not is_india_location(loc):
                continue

            desc_raw = str(j.get("descriptionTeaser") or j.get("description") or "").strip()
            desc_clean = clean_html_preserving_formatting(desc_raw) if desc_raw else ""
            apply_url = str(j.get("applyUrl") or "").strip()
            if not apply_url:
                apply_url = f"https://{host}/global/en/job/{ext_id}"
            posted_at = parse_date_to_iso(j.get("postedDate") or j.get("dateCreated"))
            work_mode = str(j.get("type") or "").strip() or None

            postings.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=company.name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=[loc],
                    workplace_type=normalize_workplace_type(work_mode, title, loc, desc_clean[:400]),
                    raw_experience_text=None,
                    skills_hint=[],
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )
            if len(postings) >= limit:
                break

        if len(jobs) < page_size:
            break
        offset += page_size

    return AdapterFetchOutcome(
        postings=postings,
        total_global=max(total_global, len(postings)),
        india_matched=len(postings),
        endpoint_url=endpoint,
    )


async def _fetch_company_postings(
    company: Company,
    *,
    client: httpx.AsyncClient,
    limit: int = 500,
    known_external_ids: set[str] | None = None,
    fast_bulk: bool = False,
) -> tuple[str, str | None, AdapterFetchOutcome]:
    ats_type = (company.ats_type or "").strip().lower()
    ats_slug = (company.ats_slug or "").strip()

    if not ats_type or ats_type == "ai_scout":
        detected_type, detected_slug = detect_ats_from_url(company.career_portal_url or "")
        if detected_type != "manual":
            ats_type = detected_type
            ats_slug = ats_slug or detected_slug
        else:
            ats_type = ats_type or "manual"

    if ats_type == "manual":
        return (
            "manual",
            ats_slug or None,
            AdapterFetchOutcome(
                postings=[],
                total_global=0,
                india_matched=0,
                endpoint_url=company.career_portal_url or "",
            ),
        )

    if ats_type != "amazon" and not ats_slug:
        raise ValueError(
            f"Missing ats_slug for {company.name} ({ats_type}). Verify ats_slug or provide a direct ATS URL."
        )

    # Unify on shared BaseJobFetcher adapters so orchestrator.py and ats_sync_service.py never drift
    def _cfg_for(a_type: str, a_slug: str) -> CompanyConfig:
        reg_cfg = COMPANIES_BY_SLUG.get(company.slug)
        if reg_cfg is not None and (reg_cfg.ats_type or "").lower() == a_type and (reg_cfg.ats_board_token or "") == a_slug:
            return reg_cfg
        return CompanyConfig(
            name=company.name,
            slug=company.slug,
            ats_type=a_type,  # type: ignore[arg-type]
            ats_board_token=a_slug,
            ats_provider=a_type,  # type: ignore[arg-type]
            career_portal_url=company.career_portal_url or "",
        )

    sem = asyncio.Semaphore(_DEFAULT_CONCURRENCY)
    if ats_type == "smartrecruiters" and fast_bulk:
        outcome = await _fetch_smartrecruiters_jobs(
            client,
            company,
            ats_slug,
            sem,
            limit=min(limit, 250),
            known_external_ids=known_external_ids,
            fast_bulk=True,
        )
    elif ats_type in {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "zwayam", "zohorecruit", "recruitee", "rippling", "bamboohr", "successfactors", "manatal", "gem", "recruiterbox", "pinpoint", "teamtailor", "personio", "atlassian"}:
        from app.fetchers.ats import (
            AshbyATSAdapter,
            AtlassianATSAdapter,
            BambooHRATSAdapter,
            GemATSAdapter,
            GreenhouseATSAdapter,
            LeverATSAdapter,
            ManatalATSAdapter,
            PersonioATSAdapter,
            PinpointATSAdapter,
            RecruiteeATSAdapter,
            RecruiterboxATSAdapter,
            RipplingATSAdapter,
            SmartRecruitersATSAdapter,
            SuccessFactorsATSAdapter,
            TeamtailorATSAdapter,
            WorkableATSAdapter,
            ZohoRecruitATSAdapter,
            ZwayamATSAdapter,
        )

        adapter_map = {
            "greenhouse": (GreenhouseATSAdapter, f"https://boards-api.greenhouse.io/v1/boards/{ats_slug}/jobs?content=true"),
            "lever": (LeverATSAdapter, f"https://api.lever.co/v0/postings/{ats_slug}?mode=json"),
            "ashby": (AshbyATSAdapter, f"https://api.ashbyhq.com/posting-api/job-board/{ats_slug}"),
            "smartrecruiters": (SmartRecruitersATSAdapter, f"https://api.smartrecruiters.com/v1/companies/{ats_slug}/postings"),
            "workable": (WorkableATSAdapter, f"https://apply.workable.com/api/v1/widget/accounts/{ats_slug}?details=true"),
            "zwayam": (ZwayamATSAdapter, "https://public.zwayam.com/jobs/search"),
            "zohorecruit": (ZohoRecruitATSAdapter, f"https://{ats_slug.split('|', 1)[0]}/recruit/v2/public/Job_Openings"),
            "recruitee": (RecruiteeATSAdapter, f"https://{ats_slug}.recruitee.com/api/offers/"),
            "rippling": (RipplingATSAdapter, f"https://api.rippling.com/platform/api/ats/v1/board/{ats_slug}/jobs"),
            "bamboohr": (BambooHRATSAdapter, f"https://{ats_slug}.bamboohr.com/careers/list"),
            "successfactors": (SuccessFactorsATSAdapter, f"https://{ats_slug}/services/rss/job/"),
            "manatal": (ManatalATSAdapter, f"https://api.manatal.com/open/v3/career-page/{ats_slug}/jobs/"),
            "gem": (GemATSAdapter, f"https://api.gem.com/job_board/v0/{ats_slug}/job_posts/"),
            "recruiterbox": (RecruiterboxATSAdapter, f"https://jsapi.recruiterbox.com/v1/openings?client_name={ats_slug}"),
            "pinpoint": (PinpointATSAdapter, f"https://{ats_slug}.pinpointhq.com/postings.json"),
            "teamtailor": (TeamtailorATSAdapter, f"https://{ats_slug}.teamtailor.com/jobs.rss"),
            "personio": (PersonioATSAdapter, f"https://{ats_slug}.jobs.personio.com/xml"),
            "atlassian": (AtlassianATSAdapter, "https://wac-management-service--comp-prd.us-east-1.prod.public.atl-paas.net/release/en/company/careers/all-jobs/composition.json"),
        }
        adapter_cls, endpoint = adapter_map[ats_type]
        if ats_type == "zohorecruit" and fast_bulk:
            adapter = adapter_cls(_cfg_for(ats_type, ats_slug), hydrate_details=False)
        else:
            adapter = adapter_cls(_cfg_for(ats_type, ats_slug))
        postings, india_total = await adapter.fetch_jobs(client, limit=min(limit, 250))
        outcome = AdapterFetchOutcome(
            postings=postings,
            total_global=getattr(adapter, "_last_portal_fetched_count", len(postings)),
            india_matched=india_total if india_total is not None else len(postings),
            endpoint_url=endpoint,
        )
    elif ats_type == "workday":
        outcome = await _fetch_workday_jobs(
            client,
            company,
            ats_slug,
            sem,
            limit=min(limit, 200),
            known_external_ids=known_external_ids,
            fast_bulk=fast_bulk,
        )
    elif ats_type == "amazon":
        outcome = await _fetch_amazon_jobs(client, company, limit=min(limit, 300))
    elif ats_type == "oracle_hcm":
        outcome = await _fetch_oracle_hcm_jobs(client, company, ats_slug, limit=min(limit, 250))
    elif ats_type == "phenom":
        outcome = await _fetch_phenom_jobs(client, company, ats_slug, limit=min(limit, 250))
    else:
        raise ValueError(f"Unsupported ATS type '{ats_type}' for config-driven sync.")

    return ats_type, ats_slug or None, outcome


async def sync_company_jobs(
    company: Company,
    db: AsyncSession,
    *,
    client: httpx.AsyncClient | None = None,
    limit: int = 500,
) -> CompanySyncResult:
    """Fetch India jobs via public ATS adapter, persist diagnostics, normalize (`X+ yrs`), and upsert."""
    owns_client = client is None
    active_client = client or httpx.AsyncClient(timeout=_HTTP_TIMEOUT, follow_redirects=True)
    now = datetime.now(timezone.utc)

    if (company.ats_type or "").strip().lower() == "ai_scout" and not (company.ats_slug or "").strip():
        active_cnt = int(company.active_jobs_count or 0)
        new_status = "success" if active_cnt > 0 else "partial"
        diag_msg = (
            "Managed via AI Scout (existing active India jobs preserved)."
            if active_cnt > 0
            else "Managed via AI Scout — configure ats_slug to enable direct ATS sync."
        )
        company.last_synced_at = now
        company.last_sync_status = new_status
        company.last_sync_message = diag_msg
        await db.commit()
        await db.refresh(company)
        if owns_client:
            await active_client.aclose()
        return CompanySyncResult(
            company=company,
            ats_type="ai_scout",
            ats_slug=company.ats_slug,
            jobs_fetched=0,
            total_global=0,
            india_matched=active_cnt,
            date_kept=active_cnt,
            jobs_added=0,
            jobs_updated=0,
            jobs_closed=0,
            active_jobs_count=active_cnt,
            last_synced_at=now,
            last_sync_status=new_status,
            last_sync_message=diag_msg,
        )

    try:
        resolved_type, resolved_slug, outcome = await _fetch_company_postings(
            company, client=active_client, limit=limit
        )
    except Exception as exc:
        diag_message = format_ats_http_error(exc, company.career_portal_url or "")
        company.last_synced_at = now
        company.last_sync_status = "error"
        company.last_sync_message = diag_message
        await db.commit()
        await db.refresh(company)
        raise RuntimeError(diag_message) from exc
    finally:
        if owns_client:
            await active_client.aclose()

    today_ist = now.astimezone(IST_ZONE).date()

    if resolved_type and not company.ats_type:
        company.ats_type = resolved_type[:30]
    if resolved_slug and not company.ats_slug:
        company.ats_slug = resolved_slug[:255]

    if resolved_type == "manual":
        diag_msg = "Manual company configuration (no automated ATS feed configured)."
        company.last_synced_at = now
        company.last_sync_status = "partial"
        company.last_sync_message = diag_msg
        await db.commit()
        await db.refresh(company)
        return CompanySyncResult(
            company=company,
            ats_type="manual",
            ats_slug=company.ats_slug,
            jobs_fetched=0,
            total_global=0,
            india_matched=0,
            date_kept=0,
            jobs_added=0,
            jobs_updated=0,
            jobs_closed=0,
            active_jobs_count=int(company.active_jobs_count or 0),
            last_synced_at=now,
            last_sync_status="partial",
            last_sync_message=diag_msg,
        )

    existing_rows = (
        await db.execute(
            select(Job.id, Job.external_job_id, Job.is_active).where(
                Job.company_id == company.id,
                Job.source_type == "synced_portal",
            )
        )
    ).all()
    existing_by_ext: dict[str, tuple[Any, bool]] = {
        ext_id: (jid, bool(is_act)) for jid, ext_id, is_act in existing_rows
    }

    rows_to_upsert: list[dict[str, Any]] = []
    live_active_ext_ids: list[str] = []
    jobs_added = 0
    jobs_updated = 0
    seen_batch_ids: set[str] = set()

    for raw_job in outcome.postings:
        if raw_job.external_job_id in seen_batch_ids:
            continue
        seen_batch_ids.add(raw_job.external_job_id)

        normalized = normalize_raw_job(raw_job)
        exp_parsed = extract_experience_range(
            title=raw_job.title,
            description=raw_job.description,
            raw_metadata=raw_job.raw_metadata or raw_job.raw_experience_text,
        )
        exp_min = exp_parsed.min_experience_years
        exp_max = exp_parsed.max_experience_years
        exp_label = exp_parsed.experience_label

        # Keep live ATS postings when posted_at is missing, null, or unparseable;
        # only drop when explicitly parsed and strictly older than 60 days.
        posted_dt = parse_posted_at(normalized.posted_at)
        is_fresh = not is_stale_posting(posted_dt, now)
        if normalized.is_walkin and normalized.walkin_date is not None and normalized.walkin_date < today_ist:
            is_fresh = False

        existed = normalized.external_job_id in existing_by_ext
        if not existed:
            if not is_fresh:
                continue
            jobs_added += 1
        else:
            jobs_updated += 1

        if is_fresh:
            live_active_ext_ids.append(normalized.external_job_id)

        rows_to_upsert.append(
            {
                "company_id": company.id,
                "external_job_id": normalized.external_job_id,
                "title": normalized.title,
                "description": normalized.description,
                "normalized_role": normalized.normalized_role,
                "seniority_level": normalized.seniority_level,
                "locations": normalized.city_names or normalized.locations or ["India"],
                "workplace_type": normalized.workplace_type,
                "experience_min_years": exp_min,
                "experience_max_years": exp_max,
                "experience_label": exp_label,
                "skills": normalized.skills,
                "apply_url": normalized.apply_url,
                "content_hash": normalized.content_hash,
                "posted_at": posted_dt,
                "first_seen_at": now,
                "last_seen_at": now,
                "is_active": is_fresh,
                "source_type": "synced_portal",
                "is_walkin": normalized.is_walkin,
                "walkin_date": normalized.walkin_date,
                "walkin_time_slot": normalized.walkin_time_slot,
                "walkin_venue": normalized.walkin_venue,
                "walkin_city": normalized.walkin_city,
                "walkin_documents_required": normalized.walkin_documents_required,
                "walkin_poc_details": normalized.walkin_poc_details,
                "walkin_category": normalized.walkin_category,
                "source_post_url": normalized.source_post_url,
            }
        )

    for idx in range(0, len(rows_to_upsert), 500):
        chunk = rows_to_upsert[idx : idx + 500]
        insert_stmt = pg_insert(Job).values(chunk)
        upsert_stmt = insert_stmt.on_conflict_do_update(
            constraint="uq_jobs_company_external_id",
            set_={
                "title": insert_stmt.excluded.title,
                "description": func.coalesce(
                    insert_stmt.excluded.description, Job.description
                ),
                "normalized_role": insert_stmt.excluded.normalized_role,
                "seniority_level": insert_stmt.excluded.seniority_level,
                "locations": insert_stmt.excluded.locations,
                "workplace_type": insert_stmt.excluded.workplace_type,
                "experience_min_years": insert_stmt.excluded.experience_min_years,
                "experience_max_years": insert_stmt.excluded.experience_max_years,
                "experience_label": insert_stmt.excluded.experience_label,
                "skills": insert_stmt.excluded.skills,
                "apply_url": insert_stmt.excluded.apply_url,
                "content_hash": insert_stmt.excluded.content_hash,
                "posted_at": func.coalesce(insert_stmt.excluded.posted_at, Job.posted_at),
                "last_seen_at": now,
                "is_active": insert_stmt.excluded.is_active,
                "source_type": "synced_portal",
            },
        )
        await db.execute(upsert_stmt)

    live_set = set(live_active_ext_ids)
    ids_to_close = [
        jid
        for ext_id, (jid, was_active) in existing_by_ext.items()
        if was_active and ext_id not in live_set
    ]
    jobs_closed = 0
    if ids_to_close:
        await db.execute(
            update(Job).where(Job.id.in_(ids_to_close)).values(is_active=False)
        )
        jobs_closed = len(ids_to_close)
        await refund_open_requests_for_closed_jobs(db, ids_to_close, commit=False)

    active_count = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.company_id == company.id,
                    Job.is_active.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )

    date_kept = len(live_active_ext_ids)
    if date_kept > 0:
        sync_status = "success"
        sync_message = (
            f"Fetched {outcome.total_global} jobs; "
            f"{outcome.india_matched} matched India; "
            f"{date_kept} kept after date filter"
        )
    else:
        sync_status = "partial"
        sync_message = (
            f"No active India openings — Fetched {outcome.total_global} jobs; "
            f"{outcome.india_matched} matched India; "
            f"{date_kept} kept after date filter"
        )

    company.active_jobs_count = active_count
    company.last_synced_at = now
    company.last_sync_status = sync_status
    company.last_sync_message = sync_message
    await db.commit()
    await db.refresh(company)

    return CompanySyncResult(
        company=company,
        ats_type=resolved_type,
        ats_slug=company.ats_slug,
        jobs_fetched=date_kept,
        total_global=outcome.total_global,
        india_matched=outcome.india_matched,
        date_kept=date_kept,
        jobs_added=jobs_added,
        jobs_updated=jobs_updated,
        jobs_closed=jobs_closed,
        active_jobs_count=active_count,
        last_synced_at=now,
        last_sync_status=sync_status,
        last_sync_message=sync_message,
    )


# ---------------------------------------------------------------------------
# Parallel, chunked bulk ATS sync engine (shared pool + dual semaphores)
# ---------------------------------------------------------------------------

BULK_HTTP_LIMITS = httpx.Limits(max_connections=80, max_keepalive_connections=40)
BULK_HTTP_TIMEOUT = httpx.Timeout(connect=5.0, read=12.0, write=5.0, pool=20.0)
GLOBAL_BULK_CONCURRENCY = 48
BULK_CHUNK_SIZE = 100
BULK_COMPANY_TIMEOUT_S = 20.0
BULK_WORKDAY_TIMEOUT_S = 30.0
BULK_EXCLUDED_ATS_TYPES = ("", "manual", "playwright_workday", "scout_indexed", "ai_scout")

PER_ATS_CONCURRENCY: dict[str, int] = {
    "zohorecruit": 15,
    "greenhouse": 18,
    "lever": 10,
    "smartrecruiters": 10,
    "ashby": 10,
    "bamboohr": 10,
    "rippling": 10,
    "recruiterbox": 8,
    "manatal": 8,
    "successfactors": 6,
    "pinpoint": 6,
    "teamtailor": 6,
    "workday": 3,
}
DEFAULT_ATS_CONCURRENCY = 6

_BULK_SYNC_LOCK = asyncio.Lock()
_BULK_CANCEL_EVENT = asyncio.Event()
_BULK_SYNC_PROGRESS: dict[str, Any] = {
    "status": "idle",
    "total": 0,
    "processed": 0,
    "succeeded": 0,
    "failed": 0,
    "jobs_upserted": 0,
    "rate_per_sec": 0.0,
    "eta_seconds": 0,
    "active_workers": 0,
    "duration_ms": 0,
    "current_chunk": 0,
    "total_chunks": 0,
    "current_companies": [],
    "cancel_requested": False,
    "started_at": None,
    "finished_at": None,
}


import json as _json
from pathlib import Path as _Path

_LAST_BULK_SYNC_PATH = _Path(__file__).resolve().parent.parent.parent / "data" / "last_bulk_sync.json"


def _persist_last_bulk_sync(snapshot: dict[str, Any]) -> None:
    try:
        _LAST_BULK_SYNC_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LAST_BULK_SYNC_PATH.write_text(_json.dumps(snapshot, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_bulk_sync_progress() -> dict[str, Any]:
    """Return a snapshot of the current/last bulk ATS sync run (persisted across restarts)."""
    if _BULK_SYNC_PROGRESS.get("status") == "idle" and _LAST_BULK_SYNC_PATH.is_file():
        try:
            saved = _json.loads(_LAST_BULK_SYNC_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and saved.get("status") in ("completed", "cancelled", "error"):
                _BULK_SYNC_PROGRESS.update(saved)
        except Exception:
            pass
    return dict(_BULK_SYNC_PROGRESS)


def request_bulk_sync_cancel() -> dict[str, Any]:
    """Signal the running bulk ATS sync to stop cleanly after the current chunk."""
    _BULK_CANCEL_EVENT.set()
    _BULK_SYNC_PROGRESS["cancel_requested"] = True
    return {"status": "cancelling"}


@dataclass(slots=True)
class _BulkFetchResult:
    company_id: Any
    company_name: str
    ats_type: str
    ats_slug: str | None
    ok: bool
    rows: list[dict[str, Any]]
    sync_status: str
    sync_message: str
    duration_ms: int
    synced_at: datetime


async def _fetch_one_for_bulk(
    company_snapshot: dict[str, Any],
    *,
    client: httpx.AsyncClient,
    global_sem: asyncio.Semaphore,
    ats_sems: dict[str, asyncio.Semaphore],
    limit_per_company: int,
    now: datetime,
    today_ist: Any,
    known_external_ids: set[str] | None = None,
) -> _BulkFetchResult:
    import time

    ats_key = (company_snapshot["ats_type"] or "").strip().lower()
    ats_sem = ats_sems.get(ats_key) or ats_sems["_default"]
    started = time.perf_counter()

    # Build a lightweight detached Company object for adapter reuse
    proxy = Company(
        id=company_snapshot["id"],
        name=company_snapshot["name"],
        slug=company_snapshot["slug"],
        career_portal_url=company_snapshot["career_portal_url"],
        ats_type=company_snapshot["ats_type"],
        ats_slug=company_snapshot["ats_slug"],
    )

    per_company_timeout = (
        BULK_WORKDAY_TIMEOUT_S if ats_key == "workday" else BULK_COMPANY_TIMEOUT_S
    )

    async with global_sem:
        async with ats_sem:
            try:
                resolved_type, resolved_slug, outcome = await asyncio.wait_for(
                    _fetch_company_postings(
                        proxy,
                        client=client,
                        limit=limit_per_company,
                        known_external_ids=known_external_ids,
                        fast_bulk=True,
                    ),
                    timeout=per_company_timeout,
                )
            except asyncio.TimeoutError:
                return _BulkFetchResult(
                    company_id=proxy.id,
                    company_name=proxy.name,
                    ats_type=ats_key,
                    ats_slug=proxy.ats_slug,
                    ok=False,
                    rows=[],
                    sync_status="error",
                    sync_message=f"Timed out (>{int(per_company_timeout)}s)",
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    synced_at=datetime.now(timezone.utc),
                )
            except Exception as exc:
                msg = format_ats_http_error(exc, proxy.career_portal_url or "")
                return _BulkFetchResult(
                    company_id=proxy.id,
                    company_name=proxy.name,
                    ats_type=ats_key,
                    ats_slug=proxy.ats_slug,
                    ok=False,
                    rows=[],
                    sync_status="error",
                    sync_message=msg,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    synced_at=datetime.now(timezone.utc),
                )

    rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_job in outcome.postings:
        if raw_job.external_job_id in seen_ids:
            continue
        seen_ids.add(raw_job.external_job_id)

        normalized = normalize_raw_job(raw_job)
        exp_parsed = extract_experience_range(
            title=raw_job.title,
            description=raw_job.description,
            raw_metadata=raw_job.raw_metadata or raw_job.raw_experience_text,
        )
        posted_dt = parse_posted_at(normalized.posted_at)
        is_fresh = not is_stale_posting(posted_dt, now)
        if (
            normalized.is_walkin
            and normalized.walkin_date is not None
            and normalized.walkin_date < today_ist
        ):
            is_fresh = False
        if not is_fresh:
            continue

        rows.append(
            {
                "company_id": proxy.id,
                "external_job_id": normalized.external_job_id,
                "title": normalized.title,
                "description": normalized.description,
                "normalized_role": normalized.normalized_role,
                "seniority_level": normalized.seniority_level,
                "locations": normalized.city_names or normalized.locations or ["India"],
                "workplace_type": normalized.workplace_type,
                "experience_min_years": exp_parsed.min_experience_years,
                "experience_max_years": exp_parsed.max_experience_years,
                "experience_label": exp_parsed.experience_label,
                "skills": normalized.skills,
                "apply_url": normalized.apply_url,
                "content_hash": normalized.content_hash,
                "posted_at": posted_dt,
                "first_seen_at": now,
                "last_seen_at": now,
                "is_active": True,
                "source_type": "synced_portal",
                "is_walkin": normalized.is_walkin,
                "walkin_date": normalized.walkin_date,
                "walkin_time_slot": normalized.walkin_time_slot,
                "walkin_venue": normalized.walkin_venue,
                "walkin_city": normalized.walkin_city,
                "walkin_documents_required": normalized.walkin_documents_required,
                "walkin_poc_details": normalized.walkin_poc_details,
                "walkin_category": normalized.walkin_category,
                "source_post_url": normalized.source_post_url,
            }
        )

    duration_ms = int((time.perf_counter() - started) * 1000)
    if rows:
        status = "success"
        msg = (
            f"Fetched {outcome.total_global} jobs; "
            f"{outcome.india_matched} matched India; "
            f"{len(rows)} kept after date filter"
        )
    else:
        status = "partial"
        msg = (
            f"No active India openings — Fetched {outcome.total_global} jobs; "
            f"{outcome.india_matched} matched India; "
            f"0 kept after date filter"
        )

    return _BulkFetchResult(
        company_id=proxy.id,
        company_name=proxy.name,
        ats_type=resolved_type or ats_key,
        ats_slug=resolved_slug or proxy.ats_slug,
        ok=True,
        rows=rows,
        sync_status=status,
        sync_message=msg,
        duration_ms=duration_ms,
        synced_at=datetime.now(timezone.utc),
    )


async def run_bulk_ats_sync(
    *,
    limit: int | None = None,
    limit_per_company: int = 250,
    chunk_size: int = BULK_CHUNK_SIZE,
    only_ats_types: tuple[str, ...] | None = None,
    only_failed: bool = False,
    status_filter: str = "all",
) -> dict[str, Any]:
    """Safely sync 2,000+ companies in parallel chunks using one shared httpx pool.

    Skips `manual`, `playwright_workday`, and `scout_indexed`. Orders by
    `last_synced_at ASC NULLS FIRST` so stalest boards run first.
    Commits each chunk of `chunk_size` (default 50) in a single PostgreSQL transaction.
    """
    import time
    from app.db.session import AsyncSessionLocal

    if _BULK_SYNC_LOCK.locked():
        return get_bulk_sync_progress()

    async with _BULK_SYNC_LOCK:
        run_started = time.perf_counter()
        _BULK_CANCEL_EVENT.clear()
        started_iso = datetime.now(timezone.utc).isoformat()
        _BULK_SYNC_PROGRESS.update(
            {
                "status": "running",
                "total": 0,
                "processed": 0,
                "succeeded": 0,
                "failed": 0,
                "jobs_upserted": 0,
                "duration_ms": 0,
                "current_chunk": 0,
                "total_chunks": 0,
                "current_companies": [],
                "cancel_requested": False,
                "started_at": started_iso,
                "finished_at": None,
            }
        )

        # 1. Load target company snapshots ordered by staleness
        async with AsyncSessionLocal() as db:
            stmt = (
                select(
                    Company.id,
                    Company.name,
                    Company.slug,
                    Company.career_portal_url,
                    Company.ats_type,
                    Company.ats_slug,
                )
                .where(
                    Company.is_active.is_(True),
                    func.lower(func.coalesce(Company.ats_type, "")).notin_(
                        BULK_EXCLUDED_ATS_TYPES
                    ),
                )
                .order_by(Company.last_synced_at.asc().nulls_first(), Company.name.asc())
            )
            if only_ats_types:
                stmt = stmt.where(
                    func.lower(func.coalesce(Company.ats_type, "")).in_(
                        tuple(t.strip().lower() for t in only_ats_types)
                    )
                )
            if only_failed or status_filter == "failed":
                stmt = stmt.where(
                    func.lower(func.coalesce(Company.last_sync_status, "")) == "error"
                )
            elif status_filter in {"verified", "partial", "waf"}:
                from sqlalchemy import or_

                active_ids_subq = (
                    select(Job.company_id)
                    .where(Job.is_active.is_(True))
                    .group_by(Job.company_id)
                )
                msg_low = func.lower(func.coalesce(Company.last_sync_message, ""))
                is_waf_expr = or_(
                    func.lower(func.coalesce(Company.ats_type, "")).in_(
                        ("playwright_workday", "scout_indexed")
                    ),
                    msg_low.like("%429%"),
                    msg_low.like("%403%"),
                    msg_low.like("%cloudflare%"),
                    msg_low.like("%blocked by portal%"),
                )
                if status_filter == "verified":
                    stmt = stmt.where(Company.id.in_(active_ids_subq))
                elif status_filter == "waf":
                    stmt = stmt.where(is_waf_expr)
                elif status_filter == "partial":
                    stmt = stmt.where(
                        ~Company.id.in_(active_ids_subq),
                        ~is_waf_expr,
                    )
            if limit and limit > 0:
                stmt = stmt.limit(limit)
            rows = (await db.execute(stmt)).all()

        snapshots = [
            {
                "id": r[0],
                "name": r[1],
                "slug": r[2],
                "career_portal_url": r[3],
                "ats_type": r[4],
                "ats_slug": r[5],
            }
            for r in rows
        ]
        total_chunks = (len(snapshots) + chunk_size - 1) // chunk_size if snapshots else 0
        _BULK_SYNC_PROGRESS["total"] = len(snapshots)
        _BULK_SYNC_PROGRESS["total_chunks"] = total_chunks

        # Preload known active external_job_ids across target companies in one fast query
        known_by_company: dict[Any, set[str]] = {}
        target_ids = [s["id"] for s in snapshots]
        if target_ids:
            async with AsyncSessionLocal() as db:
                for i in range(0, len(target_ids), 1000):
                    id_slice = target_ids[i : i + 1000]
                    known_rows = (
                        await db.execute(
                            select(Job.company_id, Job.external_job_id).where(
                                Job.company_id.in_(id_slice),
                                Job.is_active.is_(True),
                            )
                        )
                    ).all()
                    for cid, ext_id in known_rows:
                        known_by_company.setdefault(cid, set()).add(ext_id)

        global_sem = asyncio.Semaphore(GLOBAL_BULK_CONCURRENCY)
        ats_sems: dict[str, asyncio.Semaphore] = {
            ats: asyncio.Semaphore(cap) for ats, cap in PER_ATS_CONCURRENCY.items()
        }
        ats_sems["_default"] = asyncio.Semaphore(DEFAULT_ATS_CONCURRENCY)

        work_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        for snap in snapshots:
            work_queue.put_nowait(snap)

        flush_lock = asyncio.Lock()
        flush_buffer: list[tuple[dict[str, Any], _BulkFetchResult | BaseException]] = []
        flush_event = asyncio.Event()
        workers_done = asyncio.Event()
        active_names: set[str] = set()
        processed = 0
        succeeded = 0
        failed = 0
        total_upserted = 0
        cancelled = False

        def _update_rate_progress() -> None:
            elapsed_ms = int((time.perf_counter() - run_started) * 1000)
            elapsed_s = max(0.001, elapsed_ms / 1000.0)
            rate = processed / elapsed_s
            remaining = max(0, len(snapshots) - processed)
            eta_s = int(remaining / rate) if rate > 0.01 else 0
            _BULK_SYNC_PROGRESS.update(
                {
                    "processed": processed,
                    "succeeded": succeeded,
                    "failed": failed,
                    "jobs_upserted": total_upserted,
                    "rate_per_sec": round(rate, 2),
                    "eta_seconds": eta_s,
                    "current_chunk": (
                        min(total_chunks, (processed - 1) // chunk_size + 1)
                        if processed > 0
                        else 0
                    ),
                    "current_companies": list(active_names)[:3],
                    "duration_ms": elapsed_ms,
                }
            )

        async def _flush_batch(
            batch_items: list[tuple[dict[str, Any], _BulkFetchResult | BaseException]],
        ) -> None:
            nonlocal total_upserted
            if not batch_items:
                return
            flush_now = datetime.now(timezone.utc)
            chunk_job_rows: list[dict[str, Any]] = []
            chunk_company_updates: list[dict[str, Any]] = []
            touched_company_ids: list[Any] = []

            for snap, res in batch_items:
                if isinstance(res, BaseException):
                    chunk_company_updates.append(
                        {
                            "id": snap["id"],
                            "last_synced_at": flush_now,
                            "last_sync_status": "error",
                            "last_sync_message": format_ats_http_error(
                                res, snap["career_portal_url"] or ""
                            )[:500],
                        }
                    )
                    continue
                if res.rows:
                    chunk_job_rows.extend(res.rows)
                    touched_company_ids.append(res.company_id)
                chunk_company_updates.append(
                    {
                        "id": res.company_id,
                        "last_synced_at": res.synced_at,
                        "last_sync_status": res.sync_status,
                        "last_sync_message": res.sync_message[:500],
                    }
                )

            async with AsyncSessionLocal() as db:
                if chunk_job_rows:
                    for idx in range(0, len(chunk_job_rows), 500):
                        batch = chunk_job_rows[idx : idx + 500]
                        insert_stmt = pg_insert(Job).values(batch)
                        upsert_stmt = insert_stmt.on_conflict_do_update(
                            constraint="uq_jobs_company_external_id",
                            set_={
                                "title": insert_stmt.excluded.title,
                                "description": func.coalesce(
                                    insert_stmt.excluded.description,
                                    Job.description,
                                ),
                                "normalized_role": insert_stmt.excluded.normalized_role,
                                "seniority_level": insert_stmt.excluded.seniority_level,
                                "locations": insert_stmt.excluded.locations,
                                "workplace_type": insert_stmt.excluded.workplace_type,
                                "experience_min_years": insert_stmt.excluded.experience_min_years,
                                "experience_max_years": insert_stmt.excluded.experience_max_years,
                                "experience_label": insert_stmt.excluded.experience_label,
                                "skills": insert_stmt.excluded.skills,
                                "apply_url": insert_stmt.excluded.apply_url,
                                "content_hash": insert_stmt.excluded.content_hash,
                                "posted_at": func.coalesce(
                                    insert_stmt.excluded.posted_at,
                                    Job.posted_at,
                                ),
                                "last_seen_at": flush_now,
                                "is_active": True,
                                "source_type": "synced_portal",
                            },
                            where=Job.content_hash.is_distinct_from(
                                insert_stmt.excluded.content_hash
                            ),
                        )
                        await db.execute(upsert_stmt)
                    total_upserted += len(chunk_job_rows)

                if touched_company_ids:
                    counts = (
                        await db.execute(
                            select(Job.company_id, func.count(Job.id))
                            .where(
                                Job.company_id.in_(touched_company_ids),
                                Job.is_active.is_(True),
                            )
                            .group_by(Job.company_id)
                        )
                    ).all()
                    count_map = {cid: int(cnt) for cid, cnt in counts}
                    for upd in chunk_company_updates:
                        if upd["id"] in count_map:
                            upd["active_jobs_count"] = count_map[upd["id"]]

                for upd in chunk_company_updates:
                    cid = upd["id"]
                    vals = {k: v for k, v in upd.items() if k != "id"}
                    await db.execute(
                        update(Company).where(Company.id == cid).values(**vals)
                    )
                await db.commit()

        async def _db_flusher() -> None:
            """Dedicated background DB flusher: wakes every 50 companies or every 2.0s."""
            while True:
                if workers_done.is_set() and not flush_buffer:
                    return
                try:
                    await asyncio.wait_for(flush_event.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    pass
                flush_event.clear()

                batch_to_flush: list[tuple[dict[str, Any], _BulkFetchResult | BaseException]] = []
                async with flush_lock:
                    if flush_buffer:
                        batch_to_flush = list(flush_buffer)
                        flush_buffer.clear()
                if batch_to_flush:
                    await _flush_batch(batch_to_flush)
                    _update_rate_progress()

        try:
            async with httpx.AsyncClient(
                limits=BULK_HTTP_LIMITS,
                timeout=BULK_HTTP_TIMEOUT,
                follow_redirects=True,
                headers=DEFAULT_HEADERS,
            ) as client:
                flusher_task = asyncio.create_task(_db_flusher())

                async def _worker() -> None:
                    nonlocal processed, succeeded, failed, cancelled
                    while True:
                        if _BULK_CANCEL_EVENT.is_set():
                            cancelled = True
                            return
                        try:
                            snap = work_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            return

                        active_names.add(snap["name"])
                        _BULK_SYNC_PROGRESS["current_companies"] = list(active_names)[:3]
                        now = datetime.now(timezone.utc)
                        today_ist = now.astimezone(IST_ZONE).date()
                        try:
                            res: _BulkFetchResult | BaseException = await _fetch_one_for_bulk(
                                snap,
                                client=client,
                                global_sem=global_sem,
                                ats_sems=ats_sems,
                                limit_per_company=limit_per_company,
                                now=now,
                                today_ist=today_ist,
                                known_external_ids=known_by_company.get(snap["id"]),
                            )
                        except BaseException as exc:
                            res = exc
                        finally:
                            active_names.discard(snap["name"])

                        async with flush_lock:
                            processed += 1
                            if isinstance(res, BaseException) or not res.ok:
                                failed += 1
                            else:
                                succeeded += 1
                            flush_buffer.append((snap, res))
                            if len(flush_buffer) >= chunk_size:
                                flush_event.set()
                            _update_rate_progress()

                num_workers = min(GLOBAL_BULK_CONCURRENCY, len(snapshots)) if snapshots else 0
                _BULK_SYNC_PROGRESS["active_workers"] = num_workers
                try:
                    if num_workers > 0:
                        await asyncio.gather(*(_worker() for _ in range(num_workers)))
                finally:
                    _BULK_SYNC_PROGRESS["active_workers"] = 0
                    workers_done.set()
                    flush_event.set()
                    await flusher_task
                _update_rate_progress()

            _BULK_SYNC_PROGRESS["status"] = "cancelled" if cancelled else "completed"
            _BULK_SYNC_PROGRESS["current_companies"] = []
        except Exception as exc:
            _BULK_SYNC_PROGRESS["status"] = "error"
            _BULK_SYNC_PROGRESS["last_error"] = str(exc)[:300]
        finally:
            _BULK_SYNC_PROGRESS["duration_ms"] = int(
                (time.perf_counter() - run_started) * 1000
            )
            _BULK_SYNC_PROGRESS["finished_at"] = datetime.now(timezone.utc).isoformat()
            _persist_last_bulk_sync(dict(_BULK_SYNC_PROGRESS))

        return get_bulk_sync_progress()
