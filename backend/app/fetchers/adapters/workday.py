import asyncio
import random

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.diagnostics import host_throttle, is_host_cooling_down, mark_host_rate_limited
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_experience_range,
    extract_skills,
    is_india_location,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
)
from app.schemas.job import NormalizedJob


class WorkdayAdapter(BaseCompanyFetcher):
    """Reusable adapter for Workday /wday/cxs/{tenant}/{site}/jobs JSON portals."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.host = str(config.ats_config["host"])
        self.tenant = str(config.ats_config["tenant"])
        self.site = str(config.ats_config["site"])
        self.search_text = str(config.ats_config.get("search_text") or "India")

    async def _post_with_backoff(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        payload: dict,
        max_retries: int = 1,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                response = await client.post(url, headers=headers, json=payload)
                is_html_waf = (
                    "text/html" in (response.headers.get("content-type") or "").lower()
                    or "<!doctype html" in response.text[:200].lower()
                )
                if response.status_code == 429 and is_html_waf:
                    response.raise_for_status()
                if response.status_code == 429 and attempt < max_retries:
                    delay = (2.5 * (2**attempt)) + random.uniform(0.5, 1.5)
                    await asyncio.sleep(min(delay, 15.0))
                    continue
                if response.status_code in {500, 502, 503, 504} and attempt < max_retries:
                    await asyncio.sleep(1.5 * (2**attempt))
                    continue
                response.raise_for_status()
                return response
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                if exc.response.status_code not in {429, 500, 502, 503, 504} or attempt >= max_retries:
                    raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt >= max_retries:
                    raise
                await asyncio.sleep(1.5 * (2**attempt))
        assert last_exc is not None
        raise last_exc

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        cooling, remaining = is_host_cooling_down(self.host)
        if cooling:
            raise RuntimeError(
                f"HTTP 429 cooldown active for {self.host} ({remaining}s remaining) — rate_limited_429"
            )

        api_url = f"https://{self.host}/wday/cxs/{self.tenant}/{self.site}/jobs"
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": f"https://{self.host}",
            "Referer": f"https://{self.host}/en-US/{self.site}",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        }

        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        offset = 0
        page_size = 20

        async with host_throttle(self.host, max_concurrent=1):
            while True:
                if offset > 0:
                    await asyncio.sleep(random.uniform(1.5, 3.0))

                payload = {
                    "appliedFacets": {},
                    "limit": page_size,
                    "offset": offset,
                    "searchText": self.search_text,
                }
                try:
                    response = await self._post_with_backoff(client, api_url, headers, payload)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 429:
                        mark_host_rate_limited(
                            self.host,
                            retry_after_header=exc.response.headers.get("retry-after"),
                        )
                        if jobs:
                            # Preserve already-fetched real openings if a later page hits 429
                            break
                    raise

                data = response.json()
                if total_available is None and data.get("total") is not None:
                    total_available = int(data["total"])

                postings = data.get("jobPostings", []) or []
                if not postings:
                    break

                for item in postings:
                    title = str(item.get("title") or "").strip()
                    ext_path = str(item.get("externalPath") or "").strip()
                    if not title or not ext_path:
                        continue

                    bullet_fields = [str(b) for b in (item.get("bulletFields") or []) if b]
                    raw_loc = str(item.get("locationsText") or "").strip()
                    candidate_locs = [raw_loc] if raw_loc else []

                    if raw_loc and "locations" not in raw_loc.lower() and not is_india_location(raw_loc):
                        continue

                    ext_id = bullet_fields[0] if bullet_fields else ext_path.rsplit("/", 1)[-1]
                    apply_url = f"https://{self.host}/en-US/{self.site}{ext_path}"
                    locs = normalize_india_locations(candidate_locs, filter_to_india=True)
                    workplace = normalize_workplace_type(item.get("remoteType"), title, raw_loc)
                    exp_range = extract_experience_range(title, " ".join(bullet_fields))
                    skills = extract_skills(title, " ".join(bullet_fields))
                    posted_at = parse_date_to_iso(item.get("postedOn"))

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
                        return jobs, total_available

                offset += len(postings)
                if total_available is not None and offset >= total_available:
                    break
                if len(postings) < page_size:
                    break

        return jobs, total_available
