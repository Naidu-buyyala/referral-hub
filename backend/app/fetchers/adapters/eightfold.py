import httpx

from app.config.companies_registry import CompanyConfig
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


class EightfoldAdapter(BaseCompanyFetcher):
    """Reusable adapter for Eightfold PCSX portals (NVIDIA, Qualcomm, PayPal)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.base_url = str(config.ats_config["base_url"]).rstrip("/")
        self.domain = str(config.ats_config["domain"])
        self.apply_base_url = str(config.ats_config.get("apply_base_url") or f"{self.base_url}/careers/job").rstrip("/")

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"{self.base_url}/api/pcsx/search"
        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        start = 0
        page_size = 50 if (limit == 0 or limit > 50) else limit

        while True:
            params = {
                "domain": self.domain,
                "location": "India",
                "start": start,
                "num": page_size,
                "sort_by": "timestamp",
            }
            try:
                response = await request_with_retry(
                    client,
                    "GET",
                    url,
                    headers=DEFAULT_HEADERS,
                    params=params,
                )
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 403 and not jobs:
                    return await self._fetch_v2_jobs(client, limit=limit)
                raise
            payload = response.json()
            data = payload.get("data") or {}
            if total_available is None and data.get("count") is not None:
                total_available = int(data["count"])

            positions = data.get("positions") or []
            if not positions:
                if start == 0 and not jobs:
                    return await self._fetch_v2_jobs(client, limit=limit)
                break

            for item in positions:
                title = str(item.get("name") or "").strip()
                raw_id = item.get("id")
                display_id = str(item.get("displayJobId") or raw_id or "").strip()
                if not title or not display_id:
                    continue

                raw_locs = [
                    str(l).strip()
                    for l in (item.get("standardizedLocations") or item.get("locations") or [])
                    if l
                ]
                locs = normalize_india_locations(raw_locs, filter_to_india=True)
                desc = strip_html(item.get("jobDescription") or "")
                dept = str(item.get("department") or "")
                workplace = normalize_workplace_type(
                    item.get("workLocationOption"),
                    title,
                    " ".join(raw_locs),
                    desc[:400],
                )
                exp_range = extract_experience_range(title, desc[:2000])
                skills = extract_skills(title, dept, desc[:2000])
                posted_at = parse_date_to_iso(item.get("postedTs"))

                pos_url = str(item.get("canonicalPositionUrl") or item.get("positionUrl") or "").strip()
                if pos_url.startswith("/"):
                    apply_url = f"{self.base_url}{pos_url}"
                elif pos_url.startswith("http"):
                    apply_url = pos_url
                else:
                    apply_url = f"{self.apply_base_url}/{raw_id or display_id}"

                jobs.append(
                    NormalizedJob(
                        external_job_id=display_id,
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
                    return jobs, total_available

            start += len(positions)
            if total_available is not None and start >= total_available:
                break

        return jobs, total_available

    async def _fetch_v2_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        """Fallback for Eightfold tenants where /api/pcsx/search returns 403 (e.g. HSBC)."""
        url = f"{self.base_url}/api/apply/v2/jobs"
        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        start = 0
        page_size = 20

        while True:
            params = {
                "domain": self.domain,
                "location": "India",
                "start": start,
                "num": page_size,
            }
            response = await request_with_retry(
                client,
                "GET",
                url,
                headers=DEFAULT_HEADERS,
                params=params,
            )
            data = response.json() or {}
            if total_available is None and data.get("count") is not None:
                total_available = int(data["count"])

            positions = data.get("positions") or []
            if not positions:
                break

            for item in positions:
                title = str(item.get("name") or "").strip()
                raw_id = item.get("id")
                display_id = str(item.get("display_job_id") or raw_id or "").strip()
                if not title or not display_id:
                    continue

                raw_locs = [
                    str(l).strip()
                    for l in (item.get("locations") or ([item.get("location")] if item.get("location") else []))
                    if l
                ]
                locs = normalize_india_locations(raw_locs, filter_to_india=True)
                dept = str(item.get("department") or "")
                workplace = normalize_workplace_type(
                    item.get("work_location_option"),
                    title,
                    " ".join(raw_locs),
                )
                posted_at = parse_date_to_iso(item.get("t_create") or item.get("t_update"))
                pos_url = str(item.get("canonicalPositionUrl") or "").strip()
                apply_url = (
                    pos_url
                    if pos_url.startswith("http")
                    else (f"{self.base_url}{pos_url}" if pos_url.startswith("/") else f"{self.apply_base_url}/{raw_id or display_id}")
                )

                jobs.append(
                    NormalizedJob(
                        external_job_id=display_id,
                        company_name=self.company_name,
                        title=title,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=None,
                        skills=extract_skills(title, dept),
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_available

            start += len(positions)
            if total_available is not None and start >= total_available:
                break

        return jobs, total_available
