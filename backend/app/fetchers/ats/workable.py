from __future__ import annotations

import asyncio
import random

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
from app.fetchers.diagnostics import host_throttle, is_host_cooling_down, mark_host_rate_limited
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
)
from app.services.job_description_hydrator import clean_html_preserving_formatting
from app.schemas.job import RawJobPosting


WORKABLE_RATE_LIMIT_KEY = "apply.workable.com"


class WorkableATSAdapter(BaseJobFetcher):
    """Universal Workable Widget API adapter (`apply.workable.com/api/v1/widget/accounts`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(
            config.ats_board_token or config.ats_config.get("board_token") or config.slug
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        cooling, remaining = is_host_cooling_down(WORKABLE_RATE_LIMIT_KEY)
        if cooling:
            raise RuntimeError(
                f"HTTP 429 cooldown active for {WORKABLE_RATE_LIMIT_KEY} ({remaining}s remaining) — rate_limited_429"
            )

        url = f"https://apply.workable.com/api/v1/widget/accounts/{self.board_token}?details=true"
        async with host_throttle(WORKABLE_RATE_LIMIT_KEY, max_concurrent=1):
            await asyncio.sleep(random.uniform(0.6, 1.1))
            try:
                response = await request_with_retry(
                    client,
                    "GET",
                    url,
                    headers=DEFAULT_HEADERS,
                    max_retries=2,
                    backoff_base=1.5,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429:
                    mark_host_rate_limited(
                        WORKABLE_RATE_LIMIT_KEY,
                        retry_after_header=exc.response.headers.get("retry-after"),
                    )
                raise
        payload = response.json()
        raw_jobs = payload.get("jobs", []) or []
        self._last_portal_fetched_count = len(raw_jobs)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            title = str(item.get("title") or "").strip()
            if not title:
                continue

            city = str(item.get("city") or "").strip()
            state = str(item.get("state") or "").strip()
            country = str(item.get("country") or "").strip()
            loc_str = ", ".join(p for p in (city, state, country) if p)
            is_telecommuting = bool(item.get("telecommuting"))

            candidate_locs = [loc_str] if loc_str else ([] if not is_telecommuting else ["Remote"])
            if not any(is_india_or_india_remote(loc) for loc in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            shortcode = str(item.get("shortcode") or "").strip()
            if not shortcode:
                continue

            apply_url = str(
                item.get("url")
                or f"https://apply.workable.com/{self.board_token}/j/{shortcode}/"
            ).strip()
            dept = str(item.get("department") or "").strip()
            desc = clean_html_preserving_formatting(item.get("description") or "")
            reqs = clean_html_preserving_formatting(item.get("requirements") or "")
            full_desc = "\n".join(p for p in (dept, desc, reqs) if p).strip()

            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if is_telecommuting else None,
                loc_str,
                title,
            )
            posted_at = parse_date_to_iso(item.get("published_on"))

            jobs.append(
                RawJobPosting(
                    external_job_id=shortcode,
                    company_name=self.company_name,
                    title=title,
                    description=full_desc[:12000] if full_desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"department": dept, "experience": str(item.get("experience") or "")},
                )
            )

        return jobs, india_matched
