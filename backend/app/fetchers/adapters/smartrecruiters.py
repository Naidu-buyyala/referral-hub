import asyncio
import random

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_experience_range,
    extract_skills,
    is_india_location,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
)
from app.schemas.job import NormalizedJob

INDIA_SR_CITIES = (
    "india",
    "hyderabad",
    "bengaluru",
    "bangalore",
    "pune",
    "chennai",
    "gurugram",
    "gurgaon",
    "noida",
    "mumbai",
)


def _matches_india_sr(city: str, region: str, country: str, full_loc: str, title: str) -> bool:
    if country.strip().upper() == "IN":
        return True
    combined = " ".join(p for p in (city, region, country, full_loc, title) if p).lower()
    if any(token in combined for token in INDIA_SR_CITIES):
        return True
    return is_india_location(full_loc or f"{city}, {country}")


class SmartRecruitersAdapter(BaseCompanyFetcher):
    """Reusable adapter for companies hosted on SmartRecruiters Postings API."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.company_id = str(config.ats_config["company_id"])
        self.country = str(config.ats_config.get("country") or "in")
        self.fallback_to_unfiltered = bool(config.ats_config.get("fallback_to_unfiltered", False))

    async def _fetch_pages(
        self,
        client: httpx.AsyncClient,
        limit: int,
        use_country_filter: bool,
    ) -> tuple[list[NormalizedJob], int | None]:
        base_url = f"https://api.smartrecruiters.com/v1/companies/{self.company_id}/postings"
        jobs: list[NormalizedJob] = []
        total_found: int | None = None
        india_matched = 0
        offset = 0
        page_size = 100

        while True:
            if offset > 0:
                await asyncio.sleep(random.uniform(1.5, 3.0))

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
            if total_found is None and payload.get("totalFound") is not None:
                total_found = int(payload["totalFound"])

            content = payload.get("content", []) or []
            if not content:
                break

            for item in content:
                title = str(item.get("name") or "").strip()
                ext_id = str(item.get("id") or item.get("uuid") or "").strip()
                if not title or not ext_id:
                    continue

                loc_obj = item.get("location") or {}
                city = str(loc_obj.get("city") or "").strip()
                region = str(loc_obj.get("region") or "").strip()
                country_str = str(loc_obj.get("country") or "").strip()
                full_loc = str(loc_obj.get("fullLocation") or "").strip()

                if not _matches_india_sr(city, region, country_str, full_loc, title):
                    continue

                india_matched += 1
                loc_parts = [
                    p
                    for p in [
                        city,
                        region,
                        "India" if country_str.upper() in ("IN", "IND") else country_str,
                    ]
                    if p
                ]
                raw_loc = full_loc or ", ".join(loc_parts) or "India"

                dept = str((item.get("department") or {}).get("label") or "")
                exp_label = str((item.get("experienceLevel") or {}).get("label") or "")
                remote_flag = loc_obj.get("remote")
                workplace = (
                    "Remote"
                    if remote_flag is True
                    else normalize_workplace_type(None, title, raw_loc)
                )
                locs = normalize_india_locations([raw_loc], filter_to_india=True)
                exp_range = extract_experience_range(title, exp_label)
                skills = extract_skills(title, dept)
                posted_at = parse_date_to_iso(item.get("releasedDate"))
                ref = str(item.get("ref") or "").strip()
                apply_url = (
                    f"https://jobs.smartrecruiters.com/{self.company_id}/{ext_id}"
                    if not ref.startswith("https://jobs.")
                    else ref
                )

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=exp_range,
                        skills=skills,
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, (total_found if use_country_filter else india_matched)

            offset += len(content)
            if total_found is not None and offset >= total_found:
                break
            if len(content) < page_size:
                break

        return jobs, (total_found if use_country_filter else india_matched)

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        jobs, total = await self._fetch_pages(client, limit=limit, use_country_filter=True)
        if not jobs and self.fallback_to_unfiltered:
            jobs, total = await self._fetch_pages(client, limit=limit, use_country_filter=False)
        return jobs, total
