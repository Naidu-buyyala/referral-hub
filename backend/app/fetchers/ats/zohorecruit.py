from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
from app.fetchers.diagnostics import host_throttle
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


class ZohoRecruitATSAdapter(BaseJobFetcher):
    """Universal Zoho Recruit public careers API adapter.

    Expects `ats_board_token` as `<careers_host>|<pagename>` (e.g.
    `careers.zohocorp.com|Careers`). If only `<careers_host>` is provided,
    defaults `pagename` to `Careers`.
    """

    def __init__(self, config: CompanyConfig, *, hydrate_details: bool = True) -> None:
        self.config = config
        self.company_name = config.name
        self.hydrate_details = hydrate_details
        raw_token = str(
            config.ats_board_token
            or config.ats_config.get("board_token")
            or ""
        ).strip()
        if "|" in raw_token:
            host, pagename = [p.strip() for p in raw_token.split("|", 1)]
        elif raw_token:
            host, pagename = raw_token, "Careers"
        else:
            parsed = urlparse(config.career_portal_url or "")
            host = (parsed.netloc or "").strip()
            pagename = "Careers"
        self.host = host.replace("https://", "").replace("http://", "").strip("/")
        self.pagename = pagename or "Careers"

    async def _fetch_detail(
        self,
        client: httpx.AsyncClient,
        job_id: str,
        headers: dict[str, str],
    ) -> dict:
        detail_url = (
            f"https://{self.host}/recruit/v2/public/Job_Openings/{job_id}"
            f"?pagename={self.pagename}"
        )
        try:
            async with host_throttle(self.host, max_concurrent=1):
                await asyncio.sleep(0.15)
                resp = await request_with_retry(
                    client,
                    "GET",
                    detail_url,
                    headers=headers,
                    max_retries=1,
                )
            data = (resp.json() or {}).get("data") or []
            return data[0] if isinstance(data, list) and data else {}
        except Exception:
            return {}

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        if not self.host:
            raise ValueError(
                f"Missing Zoho Recruit host for {self.company_name}. "
                "Expected '<host>|<pagename>' (e.g. 'careers.zohocorp.com|Careers')."
            )

        list_url = (
            f"https://{self.host}/recruit/v2/public/Job_Openings"
            f"?pagename={self.pagename}"
        )
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "application/json",
            "Referer": f"https://{self.host}/jobs/{self.pagename}",
        }
        async with host_throttle(self.host, max_concurrent=1):
            response = await request_with_retry(
                client,
                "GET",
                list_url,
                headers=headers,
                max_retries=1,
            )

        payload = response.json() or {}
        raw_jobs = payload.get("data") or []
        if not isinstance(raw_jobs, list):
            self._last_portal_fetched_count = 0
            return [], 0

        self._last_portal_fetched_count = len(raw_jobs)
        india_items: list[tuple[dict, list[str]]] = []

        for item in raw_jobs:
            if not isinstance(item, dict):
                continue
            title = str(item.get("Posting_Title") or item.get("Job_Opening_Name") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue

            city = str(item.get("City") or "").strip()
            state = str(item.get("State") or "").strip()
            country = str(item.get("Country") or item.get("Country1") or "").strip()
            loc_str = ", ".join(p for p in (city, state, country) if p)
            candidate_locs = [loc_str] if loc_str else []
            if bool(item.get("Remote_Job")) and not candidate_locs:
                candidate_locs = ["Remote"]

            if not any(is_india_or_india_remote(loc) for loc in candidate_locs):
                continue
            india_items.append((item, candidate_locs))

        india_matched = len(india_items)
        selected = india_items if limit == 0 else india_items[:limit]

        jobs: list[RawJobPosting] = []
        for item, candidate_locs in selected:
            ext_id = str(item.get("id") or "").strip()
            detail = (
                await self._fetch_detail(client, ext_id, headers)
                if (self.hydrate_details and len(selected) <= 20)
                else {}
            )
            merged = {**item, **detail} if detail else item

            title = str(merged.get("Posting_Title") or merged.get("Job_Opening_Name") or "").strip()
            raw_desc = merged.get("Job_Description") or ""
            clean_desc = clean_html_preserving_formatting(str(raw_desc))

            city = str(merged.get("City") or "").strip()
            state = str(merged.get("State") or "").strip()
            country = str(merged.get("Country") or merged.get("Country1") or "").strip()
            full_loc = ", ".join(p for p in (city, state, country) if p)
            loc_inputs = [full_loc] if full_loc else candidate_locs
            locs = normalize_india_locations(loc_inputs, filter_to_india=True)

            raw_exp = str(merged.get("Work_Experience") or "").strip() or None
            workplace = normalize_workplace_type(
                "remote" if bool(merged.get("Remote_Job")) else None,
                full_loc,
                title,
                clean_desc[:400],
            )
            apply_url = str(
                item.get("$url")
                or merged.get("$url")
                or f"https://{self.host}/jobs/{self.pagename}/{ext_id}"
            ).strip()
            posted_at = parse_date_to_iso(
                merged.get("Date_Opened") or merged.get("Modified_Time")
            )

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=clean_desc[:12000] if clean_desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    raw_experience_text=raw_exp,
                    apply_url=apply_url,
                    posted_at=posted_at,
                    raw_metadata={
                        "industry": str(merged.get("Industry") or ""),
                        "job_type": str(merged.get("Job_Type") or ""),
                    },
                )
            )

        return jobs, india_matched
