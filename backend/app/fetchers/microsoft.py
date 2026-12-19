import asyncio
from typing import Any

import httpx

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


class MicrosoftFetcher(BaseCompanyFetcher):
    """Fetches active India jobs from Microsoft Careers Eightfold PCSX API."""

    company_name = "Microsoft"
    HOME_URL = "https://apply.careers.microsoft.com/careers"
    SEARCH_URL = "https://apply.careers.microsoft.com/api/pcsx/search"
    DETAIL_URL = "https://apply.careers.microsoft.com/api/pcsx/position_details"
    MAX_DETAIL_ENRICHMENTS = 25

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        await request_with_retry(
            client,
            "GET",
            self.HOME_URL,
            params={"location": "India"},
            headers={**DEFAULT_HEADERS, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        )

        raw_positions: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        total_available: int | None = None
        start = 0
        effective_limit = limit if limit > 0 else 5000
        max_pages = max(1, (effective_limit + 9) // 10)

        for page_idx in range(max_pages):
            if page_idx > 0:
                await asyncio.sleep(0.3)

            resp = await request_with_retry(
                client,
                "GET",
                self.SEARCH_URL,
                params={
                    "domain": "microsoft.com",
                    "query": "",
                    "location": "India",
                    "start": start,
                    "sort_by": "timestamp",
                },
                headers={
                    **DEFAULT_HEADERS,
                    "Referer": "https://apply.careers.microsoft.com/careers?location=India",
                },
            )
            data = resp.json().get("data") or {}
            if total_available is None and isinstance(data.get("count"), int):
                total_available = data["count"]

            positions = data.get("positions") or []
            if not positions:
                break

            for pos in positions:
                ext_id = str(
                    pos.get("displayJobId") or pos.get("atsJobId") or pos.get("id") or ""
                ).strip()
                if ext_id and ext_id not in seen_ids:
                    seen_ids.add(ext_id)
                    raw_positions.append(pos)
                    if len(raw_positions) >= effective_limit:
                        break

            if len(raw_positions) >= effective_limit:
                break
            start += len(positions)
            if total_available is not None and start >= total_available:
                break

        sem = asyncio.Semaphore(4)

        async def enrich(idx: int, pos: dict[str, Any]) -> NormalizedJob | None:
            fetch_detail = idx < self.MAX_DETAIL_ENRICHMENTS
            if fetch_detail:
                async with sem:
                    return await self._fetch_and_normalize_position(client, pos, fetch_detail=True)
            return await self._fetch_and_normalize_position(client, pos, fetch_detail=False)

        results = await asyncio.gather(*(enrich(i, pos) for i, pos in enumerate(raw_positions)))
        return [job for job in results if job is not None], total_available

    async def _fetch_and_normalize_position(
        self,
        client: httpx.AsyncClient,
        pos: dict[str, Any],
        *,
        fetch_detail: bool,
    ) -> NormalizedJob | None:
        ext_id = str(pos.get("displayJobId") or pos.get("atsJobId") or pos.get("id") or "").strip()
        title = str(pos.get("name") or "").strip()
        if not ext_id or not title:
            return None

        desc_text = ""
        pos_id = pos.get("id")
        if fetch_detail and pos_id:
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    self.DETAIL_URL,
                    params={
                        "position_id": str(pos_id),
                        "domain": "microsoft.com",
                        "hl": "en",
                    },
                    headers={
                        **DEFAULT_HEADERS,
                        "Referer": f"https://apply.careers.microsoft.com/careers/job/{pos_id}",
                    },
                    max_retries=1,
                )
                det = resp.json().get("data") or {}
                desc_text = strip_html(det.get("jobDescription"))
            except Exception:
                desc_text = ""

        raw_locs = list(pos.get("locations") or pos.get("standardizedLocations") or [])
        locations = normalize_india_locations(raw_locs, filter_to_india=True)
        if not locations:
            locations = ["India"]

        work_opt = pos.get("workLocationOption")
        flex = pos.get("locationFlexibility")
        workplace_type = normalize_workplace_type(
            str(work_opt) if work_opt else None,
            str(flex) if flex else None,
            title,
            desc_text,
        )

        department = str(pos.get("department") or "")
        pos_url = pos.get("positionUrl") or f"/careers/job/{pos.get('id', ext_id)}"
        apply_url = (
            pos_url
            if str(pos_url).startswith("http")
            else f"https://apply.careers.microsoft.com{pos_url}"
        )

        return NormalizedJob(
            external_job_id=ext_id,
            company_name=self.company_name,
            title=title,
            locations=locations,
            workplace_type=workplace_type,
            experience_range=extract_experience_range(desc_text, title),
            skills=extract_skills(title, department, desc_text),
            apply_url=apply_url,
            posted_at=parse_date_to_iso(pos.get("postedTs")),
        )
