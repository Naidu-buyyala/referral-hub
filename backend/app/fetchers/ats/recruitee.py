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
from app.schemas.job import RawJobPosting
from app.services.job_description_hydrator import clean_html_preserving_formatting


class RecruiteeATSAdapter(BaseJobFetcher):
    """Universal Recruitee public offers API adapter (`https://{slug}.recruitee.com/api/offers/`)."""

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
        url = f"https://{self.board_token}.recruitee.com/api/offers/"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        offers = (response.json() or {}).get("offers") or []
        if not isinstance(offers, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(offers)
        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in offers:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            ext_id = str(item.get("id") or item.get("guid") or "").strip()
            if not title or not ext_id:
                continue

            raw_loc = str(item.get("location") or "").strip()
            sub_locs = [
                ", ".join(p for p in (str(l.get("city") or ""), str(l.get("state") or ""), str(l.get("country") or "")) if p)
                for l in (item.get("locations") or [])
                if isinstance(l, dict)
            ]
            candidate_locs = [l for l in (raw_loc, *sub_locs) if l]
            if not any(is_india_or_india_remote(l) for l in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_html = "\n\n".join(
                p for p in (str(item.get("description") or ""), str(item.get("requirements") or "")) if p.strip()
            )
            desc_clean = clean_html_preserving_formatting(desc_html)
            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if item.get("remote") else ("hybrid" if item.get("hybrid") else None),
                raw_loc,
                title,
                desc_clean[:400],
            )
            apply_url = str(
                item.get("careers_url")
                or item.get("careers_apply_url")
                or f"https://{self.board_token}.recruitee.com/o/{item.get('slug') or ext_id}"
            ).strip()
            posted_at = parse_date_to_iso(item.get("published_at") or item.get("created_at"))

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
                    raw_metadata={"department": str(item.get("department") or "")},
                )
            )

        return jobs, india_matched
