from __future__ import annotations

import asyncio
import random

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


class SmartRecruitersATSAdapter(BaseJobFetcher):
    """Universal SmartRecruiters API adapter fetching full details for India postings."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(
            config.ats_board_token or config.ats_config.get("company_id") or config.slug
        )
        self.country = str(config.ats_config.get("country") or "in")
        self.fallback_to_unfiltered = bool(
            config.ats_config.get("fallback_to_unfiltered", True)
        )

    async def _fetch_detail_description(
        self,
        client: httpx.AsyncClient,
        sem: asyncio.Semaphore,
        posting_id: str,
    ) -> str:
        detail_url = (
            f"https://api.smartrecruiters.com/v1/companies/{self.board_token}/postings/{posting_id}"
        )
        async with sem:
            try:
                await asyncio.sleep(random.uniform(0.08, 0.25))
                resp = await request_with_retry(
                    client,
                    "GET",
                    detail_url,
                    headers=DEFAULT_HEADERS,
                    max_retries=2,
                )
                data = resp.json()
                sections = (data.get("jobAd") or {}).get("sections") or {}
                parts = [
                    clean_html_preserving_formatting((sections.get(key) or {}).get("text"))
                    for key in ("jobDescription", "qualifications", "additionalInformation")
                    if isinstance(sections.get(key), dict)
                ]
                return "\n".join(p for p in parts if p)[:12000]
            except Exception:
                return ""

    async def _fetch_pages(
        self,
        client: httpx.AsyncClient,
        limit: int,
        use_country_filter: bool,
    ) -> tuple[list[dict], int, int]:
        base_url = f"https://api.smartrecruiters.com/v1/companies/{self.board_token}/postings"
        matched_items: list[dict] = []
        raw_scanned = 0
        india_matched = 0
        offset = 0
        page_size = 100

        while True:
            if offset > 0:
                await asyncio.sleep(random.uniform(0.6, 1.4))

            params: dict[str, str | int] = {"limit": page_size, "offset": offset}
            if use_country_filter:
                params["country"] = self.country

            response = await request_with_retry(
                client,
                "GET",
                base_url,
                headers=DEFAULT_HEADERS,
                params=params,
            )
            payload = response.json()
            content = payload.get("content", []) or []
            total_found = int(payload.get("totalFound") or len(content))
            raw_scanned += len(content)
            if not content:
                break

            for item in content:
                title = str(item.get("name") or "").strip()
                if not title:
                    continue

                loc_obj = item.get("location") or {}
                city = str(loc_obj.get("city") or "").strip()
                region = str(loc_obj.get("region") or "").strip()
                country = str(loc_obj.get("country") or "").strip()
                full_loc = str(loc_obj.get("fullLocation") or "").strip()
                loc_text = full_loc or ", ".join(p for p in (city, region, country) if p)

                is_in = country.upper() == "IN" or is_india_or_india_remote(loc_text)
                if not is_in:
                    continue

                india_matched += 1
                if limit == 0 or len(matched_items) < limit:
                    matched_items.append(item)

            offset += len(content)
            if offset >= total_found or len(content) < page_size:
                break
            if limit > 0 and len(matched_items) >= limit:
                break
            if not use_country_filter and offset >= 600:
                break

        return matched_items, raw_scanned, india_matched

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        matched_items, raw_scanned, india_matched = await self._fetch_pages(
            client, limit, use_country_filter=True
        )
        if not matched_items and self.fallback_to_unfiltered:
            matched_items, raw_scanned, india_matched = await self._fetch_pages(
                client, limit, use_country_filter=False
            )

        self._last_portal_fetched_count = raw_scanned
        if not matched_items:
            return [], india_matched

        # Fetch full details (Basic Qualifications + description) concurrently for up to top 40 new roles cleanly
        sem = asyncio.Semaphore(4)
        detail_targets = matched_items[: min(len(matched_items), 60)]
        detail_texts = await asyncio.gather(
            *(
                self._fetch_detail_description(client, sem, str(it.get("id") or ""))
                for it in detail_targets
            ),
            return_exceptions=True,
        )

        jobs: list[RawJobPosting] = []
        for idx, item in enumerate(matched_items):
            ext_id = str(item.get("id") or "").strip()
            title = str(item.get("name") or "").strip()
            if not ext_id or not title:
                continue

            loc_obj = item.get("location") or {}
            city = str(loc_obj.get("city") or "").strip()
            region = str(loc_obj.get("region") or "").strip()
            raw_loc = ", ".join(p for p in (city, region, "India") if p) or "India"
            locs = normalize_india_locations([raw_loc], filter_to_india=False)

            exp_level = str((item.get("experienceLevel") or {}).get("label") or "").strip()
            dept = str((item.get("department") or {}).get("label") or "").strip()
            func_label = str((item.get("function") or {}).get("label") or "").strip()

            detail_desc = ""
            if idx < len(detail_texts) and isinstance(detail_texts[idx], str):
                detail_desc = detail_texts[idx]

            description = "\n".join(
                p for p in (exp_level, dept, func_label, detail_desc) if p
            ).strip()

            is_remote = bool(loc_obj.get("remote"))
            workplace = normalize_workplace_type(
                "remote" if is_remote else None,
                title,
                raw_loc,
            )
            apply_url = str(
                item.get("applyUrl")
                or f"https://jobs.smartrecruiters.com/{self.board_token}/{ext_id}"
            ).strip()
            posted_at = parse_date_to_iso(item.get("releasedDate"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=description[:12000] if description else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={"seniority": exp_level, "department": dept},
                )
            )

        return jobs, india_matched
