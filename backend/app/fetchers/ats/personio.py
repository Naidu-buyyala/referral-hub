from __future__ import annotations

import asyncio
import random
import xml.etree.ElementTree as ET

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
from app.schemas.job import RawJobPosting
from app.services.job_description_hydrator import clean_html_preserving_formatting


PERSONIO_RATE_LIMIT_KEY = "jobs.personio.com"


class PersonioATSAdapter(BaseJobFetcher):
    """Universal Personio public XML feed adapter (`https://{slug}.jobs.personio.com/xml`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(
            config.ats_board_token or config.ats_config.get("board_token") or config.slug
        ).strip()

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        cooling, remaining = is_host_cooling_down(PERSONIO_RATE_LIMIT_KEY)
        if cooling:
            raise RuntimeError(
                f"HTTP 429 cooldown active for {PERSONIO_RATE_LIMIT_KEY} ({remaining}s remaining) — rate_limited_429"
            )

        url = f"https://{self.board_token}.jobs.personio.com/xml"
        async with host_throttle(PERSONIO_RATE_LIMIT_KEY, max_concurrent=1):
            await asyncio.sleep(random.uniform(0.6, 1.1))
            try:
                response = await request_with_retry(
                    client,
                    "GET",
                    url,
                    headers={**DEFAULT_HEADERS, "Accept": "application/xml,text/xml,*/*"},
                    max_retries=2,
                    backoff_base=1.5,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429:
                    mark_host_rate_limited(
                        PERSONIO_RATE_LIMIT_KEY,
                        retry_after_header=exc.response.headers.get("retry-after"),
                    )
                raise
        root = ET.fromstring(response.text)
        pos_list = root.findall("position")
        self._last_portal_fetched_count = len(pos_list)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for pos in pos_list:
            title = (pos.findtext("name") or "").strip()
            ext_id = (pos.findtext("id") or "").strip()
            if not title or not ext_id:
                continue

            office = (pos.findtext("office") or "").strip()
            add_offs = [el.text.strip() for el in pos.findall(".//additionalOffices/office") if el.text and el.text.strip()]
            candidate_locs = [l for l in (office, *add_offs) if l]
            if not any(is_india_or_india_remote(l) for l in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_raw = pos.findtext("jobDescriptionCombined") or ""
            desc_clean = clean_html_preserving_formatting(desc_raw)
            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(None, office, title, desc_clean[:400])
            apply_url = (pos.findtext("applyUrl") or f"https://{self.board_token}.jobs.personio.com/job/{ext_id}").strip()
            posted_at = parse_date_to_iso(pos.findtext("createdAt"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )

        return jobs, india_matched
