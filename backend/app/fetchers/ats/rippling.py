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


class RipplingATSAdapter(BaseJobFetcher):
    """Universal Rippling ATS public board API adapter (`api.rippling.com/platform/api/ats/v1/board/{slug}/jobs`)."""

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
        url = f"https://api.rippling.com/platform/api/ats/v1/board/{self.board_token}/jobs"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        raw_jobs = response.json()
        if not isinstance(raw_jobs, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(raw_jobs)
        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            if not isinstance(item, dict):
                continue
            title = str(item.get("name") or "").strip()
            ext_id = str(item.get("uuid") or "").strip()
            if not title or not ext_id:
                continue

            wl = item.get("workLocation") or {}
            raw_loc = str(wl.get("label") or "").strip()
            if not raw_loc or not is_india_or_india_remote(raw_loc):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            dept = str((item.get("department") or {}).get("label") or "").strip()
            locs = normalize_india_locations([raw_loc], filter_to_india=True)
            workplace = normalize_workplace_type(None, raw_loc, title)
            apply_url = str(
                item.get("url")
                or f"https://ats.rippling.com/{self.board_token}/jobs/{ext_id}"
            ).strip()

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=dept or None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=None,
                    raw_metadata={"department": dept},
                )
            )

        return jobs, india_matched
