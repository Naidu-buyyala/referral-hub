import asyncio
from typing import Any

import httpx

from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.experience_parser import extract_experience_range as parse_experience_range
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_skills,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob


class OracleFetcher(BaseCompanyFetcher):
    """Fetches active India jobs from Oracle Recruiting Cloud REST API."""

    company_name = "Oracle"
    SITE_NUMBER = "CX_45001"
    INDIA_LOCATION_ID = "300000000106947"
    PAGE_SIZE = 25
    MAX_DETAIL_ENRICHMENTS = 25
    LIST_URL = (
        "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitions"
    )
    DETAIL_URL = (
        "https://eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/"
        "recruitingCEJobRequisitionDetails"
    )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        effective_limit = limit if limit > 0 else 5000
        requisitions: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        total_available: int | None = None
        offset = 0

        while len(requisitions) < effective_limit:
            batch_limit = min(self.PAGE_SIZE, effective_limit - len(requisitions))
            finder = (
                f"findReqs;siteNumber={self.SITE_NUMBER},"
                "facetsList=LOCATIONS;WORK_LOCATIONS;WORKPLACE_TYPES;TITLES;CATEGORIES;ORGANIZATIONS;POSTING_DATES;FLEX_FIELDS,"
                f"limit={batch_limit},offset={offset},locationId={self.INDIA_LOCATION_ID}"
            )
            resp = await request_with_retry(
                client,
                "GET",
                self.LIST_URL,
                params={
                    "onlyData": "true",
                    "expand": "requisitionList.secondaryLocations,flexFieldsFacet.values",
                    "finder": finder,
                },
                headers=DEFAULT_HEADERS,
            )
            items = resp.json().get("items") or []
            if not items:
                break

            if total_available is None and isinstance(items[0].get("TotalJobsCount"), int):
                total_available = items[0]["TotalJobsCount"]

            page_reqs = items[0].get("requisitionList") or []
            if not page_reqs:
                break

            for req in page_reqs:
                req_id = str(req.get("Id") or "").strip()
                if req_id and req_id not in seen_ids:
                    seen_ids.add(req_id)
                    requisitions.append(req)
                    if len(requisitions) >= effective_limit:
                        break

            offset += len(page_reqs)
            if len(page_reqs) < batch_limit:
                break
            if total_available is not None and offset >= total_available:
                break

        sem = asyncio.Semaphore(4)

        async def enrich(req: dict[str, Any]) -> NormalizedJob | None:
            async with sem:
                return await self._normalize_requisition(client, req, fetch_detail=True)

        results = await asyncio.gather(*(enrich(req) for req in requisitions))
        return [job for job in results if job is not None], total_available

    async def _normalize_requisition(
        self,
        client: httpx.AsyncClient,
        req: dict[str, Any],
        *,
        fetch_detail: bool,
    ) -> NormalizedJob | None:
        ext_id = str(req.get("Id") or "").strip()
        title = str(req.get("Title") or "").strip()
        if not ext_id or not title:
            return None

        detail: dict[str, Any] = {}
        if fetch_detail:
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    self.DETAIL_URL,
                    params={
                        "expand": "all",
                        "onlyData": "true",
                        "finder": f'ById;Id="{ext_id}",siteNumber={self.SITE_NUMBER}',
                    },
                    headers=DEFAULT_HEADERS,
                )
                det_items = resp.json().get("items") or []
                if det_items:
                    detail = det_items[0]
            except Exception:
                detail = {}

        raw_locations: list[str] = []
        primary_loc = detail.get("PrimaryLocation") or req.get("PrimaryLocation")
        if primary_loc:
            raw_locations.append(str(primary_loc))
        for sec in req.get("secondaryLocations") or []:
            if isinstance(sec, dict) and sec.get("Name"):
                raw_locations.append(str(sec["Name"]))

        locations = normalize_india_locations(raw_locations, filter_to_india=True)
        if not locations:
            locations = ["India"]

        from app.services.job_description_hydrator import compose_oracle_cloud_description

        full_desc = compose_oracle_cloud_description(detail) if detail else ""
        if not full_desc:
            full_desc = strip_html(
                detail.get("ShortDescriptionStr") or req.get("ShortDescriptionStr")
            )
        exp_parsed = parse_experience_range(title=title, description=full_desc)

        workplace_raw = (
            detail.get("WorkplaceType")
            or req.get("WorkplaceType")
            or req.get("WorkplaceTypeCode")
        )
        workplace_type = normalize_workplace_type(
            str(workplace_raw) if workplace_raw else None,
            title,
            full_desc[:400],
        )

        apply_url = (
            f"https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/"
            f"{self.SITE_NUMBER}/job/{ext_id}"
        )
        posted_raw = detail.get("ExternalPostedStartDate") or req.get("PostedDate")

        return NormalizedJob(
            external_job_id=ext_id,
            company_name=self.company_name,
            title=title,
            description=full_desc[:12000] if full_desc else None,
            locations=locations,
            workplace_type=workplace_type,
            experience_range=exp_parsed.experience_label,
            experience_min_years=exp_parsed.min_experience_years,
            experience_max_years=exp_parsed.max_experience_years,
            experience_label=exp_parsed.experience_label,
            seniority_level=exp_parsed.seniority_level,
            skills=extract_skills(title, full_desc[:3500]),
            apply_url=apply_url,
            posted_at=parse_date_to_iso(posted_raw),
        )
