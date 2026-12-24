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


class UrbanCompanyATSAdapter(BaseJobFetcher):
    """Official Urban Company public careers API (`www.urbanclap.com/api/v2/platform-gateway/getAllJobs`)."""

    API_URL = "https://www.urbanclap.com/api/v2/platform-gateway/getAllJobs"

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": "https://careers.urbancompany.com",
            "Referer": "https://careers.urbancompany.com/",
        }
        response = await request_with_retry(
            client,
            "POST",
            self.API_URL,
            headers=headers,
            json={},
            max_retries=1,
        )
        payload = response.json() or {}
        raw_jobs = payload.get("jobs") or []
        self._last_portal_fetched_count = len(raw_jobs)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            title = str(item.get("job_title") or "").strip()
            ext_id = str(item.get("job_id") or "").strip()
            if not title or not ext_id:
                continue

            raw_locs = [
                str(l).strip()
                for l in (item.get("location") or item.get("location_city") or [])
                if str(l).strip()
            ]
            if raw_locs and not any(is_india_or_india_remote(l) for l in raw_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_clean = clean_html_preserving_formatting(str(item.get("job_description") or ""))
            locs = normalize_india_locations(raw_locs, filter_to_india=True) if raw_locs else ["India"]
            workplace = normalize_workplace_type(None, " ".join(raw_locs), title, desc_clean[:400])
            apply_url = str(
                item.get("apply_url")
                or f"https://careers.urbancompany.com/jobDetail?jobId={ext_id}"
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
                    raw_metadata={
                        "department": str(item.get("parent_department") or ""),
                        "job_code": str(item.get("job_code") or ""),
                    },
                )
            )

        return jobs, india_matched
