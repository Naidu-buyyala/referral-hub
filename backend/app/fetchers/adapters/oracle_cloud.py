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
                exp_range = extract_experience_range(title, short_desc)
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
                        experience_range=exp_range,
                        skills=skills,
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_available

            offset += len(reqs)
            if total_available is not None and offset >= total_available:
                break
            if len(reqs) < page_size:
                break

        return jobs, total_available
