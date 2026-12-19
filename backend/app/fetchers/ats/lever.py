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


class LeverATSAdapter(BaseJobFetcher):
    """Universal Lever Postings API adapter (`api.lever.co/v0/postings`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(
            config.ats_board_token or config.ats_config.get("company_slug") or config.slug
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        url = f"https://api.lever.co/v0/postings/{self.board_token}?mode=json"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers=DEFAULT_HEADERS,
        )
        raw_jobs = response.json()
        if not isinstance(raw_jobs, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(raw_jobs)
        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            title = str(item.get("text") or "").strip()
            if not title:
                continue

            cats = item.get("categories") or {}
            raw_loc = str(cats.get("location") or "").strip()
            all_locs = [str(l) for l in (cats.get("allLocations") or []) if l]
            candidate_locs = [l for l in [raw_loc, *all_locs] if l]
            if not any(is_india_or_india_remote(loc) for loc in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = str(item.get("id") or "").strip()
            apply_url = str(item.get("hostedUrl") or self.config.careers_url).strip()
            if not ext_id:
                continue

            desc_plain = clean_html_preserving_formatting(
                str(item.get("descriptionPlain") or item.get("description") or "")
            )
            lists_text = "\n".join(
                f"{lst.get('text', '')}: {clean_html_preserving_formatting(lst.get('content'))}"
                for lst in (item.get("lists") or [])
                if isinstance(lst, dict)
            )
            full_desc = f"{desc_plain}\n{lists_text}".strip()
            team = str(cats.get("team") or cats.get("department") or "").strip()

            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(
                str(item.get("workplaceType") or ""),
                raw_loc,
                title,
                full_desc[:400],
            )
            posted_at = parse_date_to_iso(item.get("createdAt"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=full_desc[:12000] if full_desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"team": team, "commitment": str(cats.get("commitment") or "")},
                )
            )

        return jobs, india_matched
