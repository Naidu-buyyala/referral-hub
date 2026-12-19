from __future__ import annotations

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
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


class AshbyATSAdapter(BaseJobFetcher):
    """Universal Ashby Posting API adapter (`api.ashbyhq.com/posting-api/job-board`)."""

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
        url = f"https://api.ashbyhq.com/posting-api/job-board/{self.board_token}?includeCompensation=false"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers=DEFAULT_HEADERS,
        )
        payload = response.json()
        raw_jobs = payload.get("jobs", []) or []
        self._last_portal_fetched_count = len(raw_jobs)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            if item.get("isListed") is False:
                continue
            title = str(item.get("title") or "").strip()
            if not title:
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

            if not any(is_india_or_india_remote(loc) for loc in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = str(item.get("id") or item.get("jobUrl") or "").strip()
            apply_url = str(item.get("jobUrl") or item.get("applyUrl") or self.config.careers_url).strip()
            if not ext_id:
                continue

            description = clean_html_preserving_formatting(
                str(item.get("descriptionPlain") or item.get("descriptionHtml") or "")
            )
            dept = str(item.get("department") or item.get("team") or "").strip()

            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if is_remote else str(item.get("workplaceType") or ""),
                primary_loc,
                title,
            )
            posted_at = parse_date_to_iso(item.get("publishedAt") or item.get("updatedAt"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=f"{dept}\n{description}".strip()[:12000] if description or dept else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"department": dept},
                )
            )

        return jobs, india_matched
