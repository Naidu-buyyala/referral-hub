"""Pluggable India Bulk Job Aggregator (RapidAPI JSearch & Adzuna India APIs)."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import RawJobPosting

logger = logging.getLogger(__name__)
settings = get_settings()

DEFAULT_INDIA_QUERIES: tuple[str, ...] = (
    "Software Engineer India",
    "Backend Engineer Bengaluru",
    "Full Stack Developer Hyderabad",
    "Data Engineer Pune",
    "DevOps Cloud Engineer India",
    "Product Manager India",
    "Machine Learning Engineer India",
)


class IndiaBulkAggregator:
    """Ingests high-volume India job feeds from RapidAPI JSearch / Adzuna India.

    All emitted jobs are returned as `RawJobPosting` objects so they automatically
    traverse `normalize_and_upsert_batch(...)`, `extract_experience_range(...)`,
    `is_india_or_india_remote(...)`, and auto-company discovery.
    """

    def __init__(self) -> None:
        self.company_name = "India Aggregator Feed"

    @staticmethod
    def is_configured() -> bool:
        return bool(
            settings.jsearch_api_key
            or (settings.adzuna_app_id and settings.adzuna_app_key)
        )

    async def _fetch_jsearch(
        self,
        client: httpx.AsyncClient,
        queries: tuple[str, ...],
        limit_per_query: int = 30,
    ) -> list[RawJobPosting]:
        if not settings.jsearch_api_key:
            return []

        headers = {
            **DEFAULT_HEADERS,
            "x-rapidapi-key": settings.jsearch_api_key,
            "x-rapidapi-host": "jsearch.p.rapidapi.com",
        }
        results: list[RawJobPosting] = []
        seen_keys: set[tuple[str, str]] = set()

        for q in queries:
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    "https://jsearch.p.rapidapi.com/search",
                    headers=headers,
                    params={
                        "query": q,
                        "page": "1",
                        "num_pages": "3",
                        "country": "in",
                        "date_posted": "month",
                    },
                )
                data = resp.json().get("data") or []
            except Exception as exc:
                logger.warning("JSearch query '%s' failed: %s", q, exc)
                continue

            for item in data[:limit_per_query]:
                comp_name = str(item.get("employer_name") or "").strip()
                title = str(item.get("job_title") or "").strip()
                ext_id = str(item.get("job_id") or "").strip()
                if not comp_name or not title:
                    continue
                if not ext_id:
                    ext_id = hashlib.sha1(f"{comp_name}:{title}".encode()).hexdigest()[:16]

                city = str(item.get("job_city") or "").strip()
                state = str(item.get("job_state") or "").strip()
                country = str(item.get("job_country") or "IN").strip()
                loc_str = ", ".join(p for p in (city, state, country) if p) or "India"
                if item.get("job_is_remote") and "remote" not in loc_str.lower():
                    loc_str = f"Remote, {loc_str}"
                if not is_india_or_india_remote(loc_str):
                    continue

                dedupe_key = (comp_name.lower(), ext_id)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)

                desc = strip_html(str(item.get("job_description") or ""))[:6000]
                apply_url = str(item.get("job_apply_link") or item.get("job_google_link") or "").strip()
                if not apply_url:
                    continue

                req_exp = item.get("job_required_experience") or {}
                raw_exp = ""
                if isinstance(req_exp, dict) and req_exp.get("required_experience_in_months"):
                    yrs = max(0, int(round(float(req_exp["required_experience_in_months"]) / 12.0)))
                    raw_exp = f"{yrs}+ yrs"

                results.append(
                    RawJobPosting(
                        external_job_id=ext_id[:120],
                        company_name=comp_name[:120],
                        title=title[:500],
                        description=desc or None,
                        locations=normalize_india_locations([loc_str], filter_to_india=True) or ["India"],
                        workplace_type=normalize_workplace_type(
                            "remote" if item.get("job_is_remote") else None,
                            title,
                            loc_str,
                        ),
                        raw_experience_text=raw_exp or None,
                        apply_url=apply_url,
                        posted_at=parse_date_to_iso(item.get("job_posted_at_datetime_utc")),
                    )
                )
        return results

    async def _fetch_adzuna(
        self,
        client: httpx.AsyncClient,
        pages: int = 3,
    ) -> list[RawJobPosting]:
        if not (settings.adzuna_app_id and settings.adzuna_app_key):
            return []

        results: list[RawJobPosting] = []
        seen_keys: set[tuple[str, str]] = set()

        for page in range(1, pages + 1):
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    f"https://api.adzuna.com/v1/api/jobs/in/search/{page}",
                    headers=DEFAULT_HEADERS,
                    params={
                        "app_id": settings.adzuna_app_id,
                        "app_key": settings.adzuna_app_key,
                        "results_per_page": 50,
                        "max_days_old": 30,
                        "what": "software engineer developer data product",
                    },
                )
                items = resp.json().get("results") or []
            except Exception as exc:
                logger.warning("Adzuna India page %s failed: %s", page, exc)
                continue

            for item in items:
                comp_obj: dict[str, Any] = item.get("company") or {}
                comp_name = str(comp_obj.get("display_name") or "").strip()
                title = str(item.get("title") or "").strip()
                ext_id = str(item.get("id") or "").strip()
                if not comp_name or not title or not ext_id:
                    continue

                loc_obj: dict[str, Any] = item.get("location") or {}
                loc_str = str(loc_obj.get("display_name") or "India").strip()
                if not is_india_or_india_remote(loc_str):
                    loc_str = f"{loc_str}, India" if "india" not in loc_str.lower() else loc_str
                if not is_india_or_india_remote(loc_str):
                    continue

                dedupe_key = (comp_name.lower(), ext_id)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)

                apply_url = str(item.get("redirect_url") or "").strip()
                if not apply_url:
                    continue
                desc = strip_html(str(item.get("description") or ""))[:6000]

                results.append(
                    RawJobPosting(
                        external_job_id=ext_id[:120],
                        company_name=comp_name[:120],
                        title=title[:500],
                        description=desc or None,
                        locations=normalize_india_locations([loc_str], filter_to_india=True) or ["India"],
                        workplace_type=normalize_workplace_type(None, title, loc_str),
                        apply_url=apply_url,
                        posted_at=parse_date_to_iso(item.get("created")),
                    )
                )
        return results

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        queries: tuple[str, ...] = DEFAULT_INDIA_QUERIES,
    ) -> list[RawJobPosting]:
        """Run configured India aggregator APIs concurrently and return raw postings."""
        if not self.is_configured():
            return []

        j_task = self._fetch_jsearch(client, queries)
        a_task = self._fetch_adzuna(client)
        j_rows, a_rows = await asyncio.gather(j_task, a_task)
        return [*j_rows, *a_rows]
