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


class LeverAdapter(BaseCompanyFetcher):
    """Reusable adapter for companies hosted on Lever Postings API."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.company_slug = str(config.ats_config["company_slug"])

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"https://api.lever.co/v0/postings/{self.company_slug}?mode=json"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers=DEFAULT_HEADERS,
        )
        raw_jobs = response.json()
        if not isinstance(raw_jobs, list):
            return [], 0

        jobs: list[NormalizedJob] = []
        india_total = 0

        for item in raw_jobs:
            title = str(item.get("text") or "").strip()
            if not title:
                continue

            cats = item.get("categories") or {}
            raw_loc = str(cats.get("location") or "").strip()
            all_locs = [str(l) for l in (cats.get("allLocations") or []) if l]
            candidate_locs = [l for l in [raw_loc, *all_locs] if l]
            if not any(is_india_location(loc) for loc in candidate_locs):
                continue

            india_total += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = str(item.get("id") or "").strip()
            apply_url = str(item.get("hostedUrl") or item.get("applyUrl") or self.config.career_portal_url).strip()
            if not ext_id:
                continue

            desc = strip_html(item.get("descriptionPlain") or item.get("description"))
            team = str(cats.get("team") or cats.get("department") or "")
            workplace = normalize_workplace_type(item.get("workplaceType"), raw_loc, title, desc[:500])
            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            exp_range = extract_experience_range(title, desc[:2500])
            skills = extract_skills(title, team, desc[:2500])
            posted_at = parse_date_to_iso(item.get("createdAt"))

            jobs.append(
                NormalizedJob(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc[:12000] if desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    experience_range=exp_range,
                    skills=skills,
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )

        return jobs, india_total
