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


class BambooHRATSAdapter(BaseJobFetcher):
    """Universal BambooHR public careers list adapter (`https://{slug}.bamboohr.com/careers/list`)."""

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
        url = f"https://{self.board_token}.bamboohr.com/careers/list"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        raw_jobs = (response.json() or {}).get("result") or []
        if not isinstance(raw_jobs, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(raw_jobs)
        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            if not isinstance(item, dict):
                continue
            title = str(item.get("jobOpeningName") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue

            ats_loc = item.get("atsLocation") or {}
            loc_obj = item.get("location") or {}
            city = str(ats_loc.get("city") or loc_obj.get("city") or "").strip()
            state = str(ats_loc.get("state") or ats_loc.get("province") or loc_obj.get("state") or "").strip()
            country = str(ats_loc.get("country") or "").strip()
            raw_loc = ", ".join(p for p in (city, state, country) if p)
            if not raw_loc or not is_india_or_india_remote(raw_loc):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            dept = str(item.get("departmentLabel") or "").strip()
            emp_type = str(item.get("employmentStatusLabel") or "").strip()
            locs = normalize_india_locations([raw_loc], filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if item.get("isRemote") else None,
                raw_loc,
                title,
            )
            apply_url = f"https://{self.board_token}.bamboohr.com/careers/{ext_id}"
            desc = " · ".join(p for p in (dept, emp_type) if p) or None

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=None,
                    raw_metadata={"department": dept, "employment_type": emp_type},
                )
            )

        return jobs, india_matched
