from __future__ import annotations

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    request_with_retry,
)
from app.schemas.job import RawJobPosting
from app.services.job_description_hydrator import clean_html_preserving_formatting


class RecruiterboxATSAdapter(BaseJobFetcher):
    """Universal Trakstar Hire / Recruiterbox JSON API adapter (`jsapi.recruiterbox.com/v1/openings`)."""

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
        url = f"https://jsapi.recruiterbox.com/v1/openings?client_name={self.board_token}&limit=100"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        raw_jobs = (response.json() or {}).get("objects") or []
        if not isinstance(raw_jobs, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(raw_jobs)
        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue

            lo = item.get("location") or {}
            raw_loc = ", ".join(
                p for p in (
                    str(lo.get("city") or "").strip(),
                    str(lo.get("state") or "").strip(),
                    str(lo.get("country") or "").strip(),
                ) if p
            )
            if not raw_loc or not is_india_or_india_remote(raw_loc):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_clean = clean_html_preserving_formatting(str(item.get("description") or ""))
            locs = normalize_india_locations([raw_loc], filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if item.get("allows_remote") else None,
                raw_loc,
                title,
                desc_clean[:400],
            )
            apply_url = str(
                item.get("hosted_url")
                or f"https://{self.board_token}.hire.trakstar.com/jobs/{ext_id}/"
            ).strip()

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=None,
                )
            )

        return jobs, india_matched
