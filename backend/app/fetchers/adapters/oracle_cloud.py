import asyncio
import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.experience_parser import extract_experience_range as parse_experience_range
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_skills,
    is_india_location,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob


class OracleCloudAdapter(BaseCompanyFetcher):
    """Reusable adapter for Oracle Cloud HCM recruitingCEJobRequisitions endpoints."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.base_url = str(config.ats_config["base_url"]).rstrip("/")
        self.site_number = str(config.ats_config.get("site_number") or "CX_1001")
        self.keyword = str(config.ats_config.get("keyword") or "India")

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"{self.base_url}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        offset = 0
        page_size = 50 if (limit == 0 or limit > 50) else limit

        while True:
            finder = f"findReqs;siteNumber={self.site_number},limit={page_size},offset={offset},keyword={self.keyword}"
            params = {
                "onlyData": "true",
                "expand": "requisitionList.secondaryLocations",
                "finder": finder,
            }
            response = await request_with_retry(
                client,
                "GET",
                url,
                headers=DEFAULT_HEADERS,
                params=params,
            )
            data = response.json()
            items = data.get("items") or []
            if not items:
                break

            block = items[0]
            if total_available is None and block.get("TotalJobsCount") is not None:
                total_available = int(block["TotalJobsCount"])

            reqs = block.get("requisitionList") or []
            if not reqs:
                break

            for item in reqs:
                title = str(item.get("Title") or "").strip()
                ext_id = str(item.get("Id") or "").strip()
                if not title or not ext_id:
                    continue

                primary_loc = str(item.get("PrimaryLocation") or "").strip()
                sec_locs = [
                    str(s.get("Name") or "").strip()
                    for s in (item.get("secondaryLocations") or [])
                    if s.get("Name")
                ]
                candidate_locs = [l for l in [primary_loc, *sec_locs] if l]
                if candidate_locs and not any(is_india_location(l) for l in candidate_locs):
                    continue

                locs = normalize_india_locations(candidate_locs, filter_to_india=True)
                short_desc = strip_html(item.get("ShortDescriptionStr") or "")
                workplace = normalize_workplace_type(item.get("WorkplaceType"), title, primary_loc, short_desc[:300])
                exp_parsed = parse_experience_range(title=title, description=short_desc)
                skills = extract_skills(title, short_desc)
                posted_at = parse_date_to_iso(item.get("PostedDate"))
                apply_url = f"{self.base_url}/hcmUI/CandidateExperience/en/sites/{self.site_number}/job/{ext_id}"

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        description=short_desc[:12000] if short_desc else None,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=exp_parsed.experience_label,
                        experience_min_years=exp_parsed.min_experience_years,
                        experience_max_years=exp_parsed.max_experience_years,
                        experience_label=exp_parsed.experience_label,
                        seniority_level=exp_parsed.seniority_level,
                        skills=skills,
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    await self._hydrate_teaser_jobs(client, jobs)
                    return jobs, total_available

            offset += len(reqs)
            if total_available is not None and offset >= total_available:
                break
            if len(reqs) < page_size:
                break

        await self._hydrate_teaser_jobs(client, jobs)
        return jobs, total_available

    async def _hydrate_teaser_jobs(
        self,
        client: httpx.AsyncClient,
        jobs: list[NormalizedJob],
    ) -> None:
        """Fetch full official descriptions via recruitingCEJobRequisitionDetails for short teasers."""
        targets = [j for j in jobs if len(j.description or "") < 600 and j.external_job_id]
        if not targets:
            return
        from app.services.job_description_hydrator import compose_oracle_cloud_description

        detail_url = f"{self.base_url}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
        sem = asyncio.Semaphore(4)

        async def _hydrate_one(job: NormalizedJob) -> None:
            async with sem:
                try:
                    resp = await client.get(
                        detail_url,
                        params={
                            "onlyData": "true",
                            "expand": "all",
                            "finder": f'ById;Id="{job.external_job_id}",siteNumber={self.site_number}',
                        },
                        headers={**DEFAULT_HEADERS, "Accept": "application/json"},
                        timeout=12.0,
                    )
                    if resp.status_code != 200:
                        return
                    items = (resp.json() or {}).get("items") or []
                    if not items or not isinstance(items[0], dict):
                        return
                    full_desc = compose_oracle_cloud_description(items[0])
                    if len(full_desc) > len(job.description or ""):
                        job.description = full_desc
                        exp_parsed = parse_experience_range(title=job.title, description=full_desc)
                        if exp_parsed.min_experience_years is not None:
                            job.experience_range = exp_parsed.experience_label
                            job.experience_min_years = exp_parsed.min_experience_years
                            job.experience_max_years = exp_parsed.max_experience_years
                            job.experience_label = exp_parsed.experience_label
                        if exp_parsed.seniority_level:
                            job.seniority_level = exp_parsed.seniority_level
                        extracted = extract_skills(job.title, full_desc[:3500])
                        if extracted:
                            job.skills = list(dict.fromkeys([*extracted, *(job.skills or [])]))[:12]
                except Exception:
                    pass

        await asyncio.gather(*(_hydrate_one(j) for j in targets))
