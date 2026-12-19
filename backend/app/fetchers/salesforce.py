import asyncio
from typing import Any

import httpx

from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_experience_range,
    extract_skills,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob


class SalesforceFetcher(BaseCompanyFetcher):
    """Fetches active India jobs from Salesforce's Workday CXS endpoint."""

    company_name = "Salesforce"
    BASE_URL = "https://salesforce.wd12.myworkdayjobs.com/wday/cxs/salesforce/External_Career_Site"
    JOBS_URL = f"{BASE_URL}/jobs"
    PUBLIC_SITE_URL = "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site"
    DEFAULT_INDIA_COUNTRY_FACET_KEY = (
        "CF_-_REC_-_LRV_-_Job_Posting_Anchor_-_Country_from_Job_Posting_Location_Extended"
    )
    DEFAULT_INDIA_COUNTRY_ID = "c4f78be1a8f14da0ab49ce1162348a5e"
    MAX_DETAIL_ENRICHMENTS = 100

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        headers = {**DEFAULT_HEADERS, "Content-Type": "application/json"}
        applied_facets = {
            self.DEFAULT_INDIA_COUNTRY_FACET_KEY: [self.DEFAULT_INDIA_COUNTRY_ID]
        }

        effective_limit = limit if limit > 0 else 5000
        page_limit = min(effective_limit, 20)
        listings: list[dict[str, Any]] = []
        total_available: int | None = None
        offset = 0

        while len(listings) < effective_limit:
            batch_limit = min(page_limit, effective_limit - len(listings))
            payload = {
                "appliedFacets": applied_facets,
                "limit": batch_limit,
                "offset": offset,
                "searchText": "",
            }
            resp = await request_with_retry(
                client,
                "POST",
                self.JOBS_URL,
                json=payload,
                headers=headers,
            )
            data = resp.json()
            if total_available is None and isinstance(data.get("total"), int) and data["total"] > 0:
                total_available = data["total"]

            postings = data.get("jobPostings") or []
            if not postings:
                break

            listings.extend(postings)
            offset += len(postings)
            if (total_available is not None and offset >= total_available) or len(postings) < batch_limit:
                break

        listings = listings[:effective_limit]
        sem = asyncio.Semaphore(8)

        async def enrich(idx: int, listing: dict[str, Any]) -> NormalizedJob | None:
            fetch_detail = idx < self.MAX_DETAIL_ENRICHMENTS
            if fetch_detail:
                async with sem:
                    return await self._fetch_and_normalize_detail(client, listing, fetch_detail=True)
            return await self._fetch_and_normalize_detail(client, listing, fetch_detail=False)

        results = await asyncio.gather(*(enrich(i, item) for i, item in enumerate(listings)))
        return [job for job in results if job is not None], total_available

    async def _fetch_and_normalize_detail(
        self,
        client: httpx.AsyncClient,
        listing: dict[str, Any],
        *,
        fetch_detail: bool,
    ) -> NormalizedJob | None:
        ext_path = str(listing.get("externalPath") or "").strip()
        title = str(listing.get("title") or "").strip()
        bullet_id = (listing.get("bulletFields") or [""])[0]

        detail: dict[str, Any] = {}
        if fetch_detail and ext_path:
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    f"{self.BASE_URL}{ext_path}",
                    headers=DEFAULT_HEADERS,
                )
                detail = resp.json().get("jobPostingInfo") or {}
            except Exception:
                detail = {}

        ext_id = str(detail.get("jobReqId") or bullet_id or detail.get("id") or "").strip()
        final_title = str(detail.get("title") or title).strip()
        if not ext_id or not final_title:
            return None

        raw_locations: list[str] = []
        if detail.get("location"):
            raw_locations.append(str(detail["location"]))
        for add_loc in detail.get("additionalLocations") or []:
            raw_locations.append(str(add_loc))
        if not raw_locations and listing.get("locationsText"):
            loc_text = str(listing["locationsText"])
            if "location" not in loc_text.lower():
                raw_locations.append(loc_text)

        locations = normalize_india_locations(raw_locations, filter_to_india=True)
        if not locations:
            locations = ["India"]

        desc_text = strip_html(detail.get("jobDescription"))
        remote_type = detail.get("remoteType")
        workplace_type = normalize_workplace_type(
            str(remote_type) if remote_type else None,
            final_title,
            desc_text,
        )

        apply_url = str(detail.get("externalUrl") or f"{self.PUBLIC_SITE_URL}{ext_path}")
        posted_raw = detail.get("startDate") or detail.get("postedOn") or listing.get("postedOn")

        return NormalizedJob(
            external_job_id=ext_id,
            company_name=self.company_name,
            title=final_title,
            locations=locations,
            workplace_type=workplace_type,
            experience_range=extract_experience_range(desc_text),
            skills=extract_skills(final_title, desc_text),
            apply_url=apply_url,
            posted_at=parse_date_to_iso(posted_raw),
        )
