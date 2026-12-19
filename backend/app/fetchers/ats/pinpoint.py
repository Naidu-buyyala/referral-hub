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


class PinpointATSAdapter(BaseJobFetcher):
    """Universal Pinpoint HQ JSON adapter (`https://{slug}.pinpointhq.com/postings.json`)."""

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
        url = f"https://{self.board_token}.pinpointhq.com/postings.json"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        raw_jobs = (response.json() or {}).get("data") or []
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

            raw_loc = str((item.get("location") or {}).get("name") or "").strip()
            if not raw_loc or not is_india_or_india_remote(raw_loc):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_html = "\n\n".join(
                p for p in (
                    str(item.get("description") or ""),
                    str(item.get("key_responsibilities") or ""),
                    str(item.get("skills_knowledge_expertise") or ""),
                ) if p.strip()
            )
            desc_clean = clean_html_preserving_formatting(desc_html)
            locs = normalize_india_locations([raw_loc], filter_to_india=True)
            workplace = normalize_workplace_type(
                str(item.get("workplace_type") or ""),
                raw_loc,
                title,
                desc_clean[:400],
            )
            apply_url = str(
                item.get("url")
                or f"https://{self.board_token}.pinpointhq.com/postings/{ext_id}"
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
                )
            )

        return jobs, india_matched
