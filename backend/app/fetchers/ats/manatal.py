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


class ManatalATSAdapter(BaseJobFetcher):
    """Universal Manatal Career Page JSON adapter (`api.manatal.com/open/v3/career-page/{slug}/jobs/`)."""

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
        url = f"https://api.manatal.com/open/v3/career-page/{self.board_token}/jobs/"
        jobs: list[RawJobPosting] = []
        india_matched = 0
        raw_scanned = 0
        next_url: str | None = url
        pages = 0

        while next_url and pages < 5:
            pages += 1
            response = await request_with_retry(
                client,
                "GET",
                next_url,
                headers={**DEFAULT_HEADERS, "Accept": "application/json"},
                max_retries=1,
            )
            payload = response.json() or {}
            items = payload.get("results") or []
            if not items:
                break
            raw_scanned += len(items)

            for item in items:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("position_name") or "").strip()
                ext_id = str(item.get("hash") or item.get("id") or "").strip()
                if not title or not ext_id:
                    continue

                raw_loc = str(item.get("location_display") or "").strip()
                if not raw_loc:
                    raw_loc = ", ".join(
                        p for p in (
                            str(item.get("city") or "").strip(),
                            str(item.get("state") or "").strip(),
                            str(item.get("country") or "").strip(),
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
                    "remote" if item.get("is_remote") else None,
                    raw_loc,
                    title,
                    desc_clean[:400],
                )
                apply_url = f"https://www.careers-page.com/{self.board_token}/job/{ext_id}"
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

            if limit > 0 and len(jobs) >= limit:
                break
            next_url = payload.get("next") or None

        self._last_portal_fetched_count = raw_scanned
        return jobs, india_matched
