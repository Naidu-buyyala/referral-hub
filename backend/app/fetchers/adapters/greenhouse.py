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


class GreenhouseAdapter(BaseCompanyFetcher):
    """Reusable adapter for companies hosted on Greenhouse Boards API."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(config.ats_config["board_token"])

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"https://boards-api.greenhouse.io/v1/boards/{self.board_token}/jobs?content=true"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers=DEFAULT_HEADERS,
        )
        payload = response.json()
        raw_jobs = payload.get("jobs", []) or []

        jobs: list[NormalizedJob] = []
        india_total = 0

        for item in raw_jobs:
            title = str(item.get("title") or "").strip()
            if not title:
                continue

            raw_loc_name = str((item.get("location") or {}).get("name") or "").strip()
            office_locs = [
                str(off.get("location") or off.get("name") or "").strip()
                for off in (item.get("offices") or [])
            ]
            candidate_locs = [loc for loc in [raw_loc_name, *office_locs] if loc]
            if not any(is_india_location(loc) for loc in candidate_locs):
                continue

            india_total += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = str(item.get("id") or "").strip()
            apply_url = str(item.get("absolute_url") or self.config.career_portal_url).strip()
            if not ext_id:
                continue

            content_text = strip_html(item.get("content"))
            depts = " ".join(str(d.get("name") or "") for d in (item.get("departments") or []))
            locs = normalize_india_locations(candidate_locs, filter_to_india=True)
            workplace = normalize_workplace_type(None, raw_loc_name, title, content_text[:500])
            exp_range = extract_experience_range(title, content_text[:2500])
            skills = extract_skills(title, depts, content_text[:2500])
            posted_at = parse_date_to_iso(item.get("updated_at") or item.get("first_published"))

            jobs.append(
                NormalizedJob(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=content_text[:12000] if content_text else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    experience_range=exp_range,
                    skills=skills,
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )

        return jobs, india_total
