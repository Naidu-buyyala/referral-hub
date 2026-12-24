from __future__ import annotations

import html
import re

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
from app.schemas.job import RawJobPosting
from app.services.job_description_hydrator import clean_html_preserving_formatting

GUID_RE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.I,
)


class KekaATSAdapter(BaseJobFetcher):
    """Universal Keka public careers adapter (`https://{tenant}.keka.com/careers/`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        token = str(
            config.ats_board_token or config.ats_config.get("board_token") or ""
        ).strip()
        if not token and "keka.com" in (config.career_portal_url or "").lower():
            host = config.career_portal_url.split("://", 1)[-1].split("/", 1)[0]
            token = host.split(".", 1)[0]
        self.tenant = token or config.slug

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        base = f"https://{self.tenant}.keka.com"
        info_url = f"{base}/careers/api/organization/default/careerportalinfo"
        info_resp = await request_with_retry(
            client,
            "GET",
            info_url,
            headers=DEFAULT_HEADERS,
            max_retries=1,
        )
        info_data = info_resp.json() or {}
        bg_path = str(info_data.get("careersBackgroundPath") or "")
        match = GUID_RE.search(bg_path)
        if not match:
            self._last_portal_fetched_count = 0
            return [], 0

        company_guid = match.group(0)
        jobs_url = f"{base}/careers/api/embedjobs/default/active/{company_guid}"
        jobs_resp = await request_with_retry(
            client,
            "GET",
            jobs_url,
            headers=DEFAULT_HEADERS,
            max_retries=1,
        )
        raw_jobs = jobs_resp.json()
        if not isinstance(raw_jobs, list):
            raw_jobs = []
        self._last_portal_fetched_count = len(raw_jobs)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for item in raw_jobs:
            title = html.unescape(str(item.get("title") or "")).strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue

            raw_locs = item.get("jobLocations") or []
            candidate_locs: list[str] = []
            for loc in raw_locs:
                if isinstance(loc, dict):
                    parts = [
                        str(loc.get("city") or "").strip(),
                        str(loc.get("state") or "").strip(),
                        str(loc.get("countryName") or "").strip(),
                    ]
                    joined = ", ".join(p for p in parts if p)
                    if joined:
                        candidate_locs.append(joined)
                elif isinstance(loc, str) and loc.strip():
                    candidate_locs.append(loc.strip())

            # Keka tenants here are India-based; if jobLocations is empty, treat as India
            if candidate_locs and not any(is_india_or_india_remote(l) for l in candidate_locs):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_html = str(item.get("description") or "")
            desc_clean = clean_html_preserving_formatting(desc_html)
            locs = normalize_india_locations(candidate_locs, filter_to_india=True) if candidate_locs else ["India"]
            workplace = normalize_workplace_type(None, " ".join(candidate_locs), title, desc_clean[:400])
            apply_url = f"{base}/careers/jobdetails/{ext_id}"
            posted_at = parse_date_to_iso(item.get("publishedOn"))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={
                        "department": str(item.get("departmentName") or ""),
                        "experience": str(item.get("experience") or ""),
                    },
                )
            )

        return jobs, india_matched
