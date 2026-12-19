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


class GreenhouseATSAdapter(BaseJobFetcher):
    """Universal Greenhouse Boards API adapter (`boards-api.greenhouse.io`)."""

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
        url = f"https://boards-api.greenhouse.io/v1/boards/{self.board_token}/jobs?content=true"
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
            title = str(item.get("title") or "").strip()
            if not title:
                continue

            raw_loc_name = str((item.get("location") or {}).get("name") or "").strip()
            office_locs = [
                str(off.get("location") or off.get("name") or "").strip()
                for off in (item.get("offices") or [])
            ]
            candidate_locs = [loc for loc in [raw_loc_name, *office_locs] if loc]
            if not any(is_india_or_india_remote(loc) for loc in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = str(item.get("id") or "").strip()
            apply_url = str(item.get("absolute_url") or self.config.careers_url).strip()
            if not ext_id:
                continue

            content_text = clean_html_preserving_formatting(item.get("content"))
            depts = ", ".join(
                str(d.get("name") or "").strip()
                for d in (item.get("departments") or [])
                if str(d.get("name") or "").strip()
            )
            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(None, raw_loc_name, title, content_text[:500])
            posted_at = parse_date_to_iso(item.get("updated_at") or item.get("first_published"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=f"{depts}\n\n{content_text}".strip()[:12000],
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"departments": depts, "raw_location": raw_loc_name},
                )
            )

        return jobs, india_matched
