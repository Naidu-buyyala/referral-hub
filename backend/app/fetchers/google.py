import json
import re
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

_CALLBACK_RE = re.compile(
    r"AF_initDataCallback\(\{key:\s*'ds:1',\s*hash:\s*'[^']+',\s*data:(.*?),\s*sideChannel:",
    re.DOTALL,
)


class GoogleFetcher(BaseCompanyFetcher):
    """Fetches active India jobs from Google Careers public search pages."""

    company_name = "Google"
    SEARCH_URL = "https://www.google.com/about/careers/applications/jobs/results/"

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        jobs: list[NormalizedJob] = []
        seen_ids: set[str] = set()
        total_available: int | None = None
        page = 1
        effective_limit = limit if limit > 0 else 5000
        max_pages = max(1, (effective_limit + 19) // 20)

        headers = {
            **DEFAULT_HEADERS,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        while len(jobs) < effective_limit and page <= max_pages:
            resp = await request_with_retry(
                client,
                "GET",
                self.SEARCH_URL,
                params={"location": "India", "page": page},
                headers=headers,
            )
            raw_items, page_total = self._extract_jobs_payload(resp.text)
            if total_available is None and page_total is not None:
                total_available = page_total
            if not raw_items:
                break

            for item in raw_items:
                parsed = self._normalize_item(item)
                if parsed and parsed.external_job_id not in seen_ids:
                    seen_ids.add(parsed.external_job_id)
                    jobs.append(parsed)
                    if len(jobs) >= effective_limit:
                        break

            if total_available is not None and len(jobs) >= total_available:
                break
            page += 1

        return jobs, total_available

    @staticmethod
    def _extract_jobs_payload(html: str) -> tuple[list[Any], int | None]:
        match = _CALLBACK_RE.search(html)
        if not match:
            return [], None
        data = json.loads(match.group(1))
        total = data[2] if isinstance(data, list) and len(data) > 2 and isinstance(data[2], int) else None
        items = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else []
        return items, total

    @staticmethod
    def _safe_html_slot(item: list[Any], idx: int) -> str:
        if len(item) <= idx or not item[idx]:
            return ""
        slot = item[idx]
        if isinstance(slot, list) and len(slot) > 1 and isinstance(slot[1], str):
            return strip_html(slot[1])
        if isinstance(slot, str):
            return strip_html(slot)
        return ""

    def _normalize_item(self, item: list[Any]) -> NormalizedJob | None:
        if not isinstance(item, list) or len(item) < 10:
            return None

        job_id = str(item[0] or "").strip()
        title = str(item[1] or "").strip()
        if not job_id or not title:
            return None

        raw_locations: list[str] = []
        if isinstance(item[9], list):
            for loc_entry in item[9]:
                if isinstance(loc_entry, list) and loc_entry and isinstance(loc_entry[0], str):
                    raw_locations.append(loc_entry[0])

        locations = normalize_india_locations(raw_locations, filter_to_india=True)
        if not locations:
            locations = ["India"]

        resp_text = self._safe_html_slot(item, 3)
        quals_text = self._safe_html_slot(item, 4)
        desc_text = self._safe_html_slot(item, 10)
        pref_text = self._safe_html_slot(item, 19)

        posted_at = None
        if len(item) > 12 and isinstance(item[12], list) and item[12]:
            posted_at = parse_date_to_iso(item[12][0])

        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        apply_url = f"{self.SEARCH_URL}{job_id}-{slug}" if slug else f"{self.SEARCH_URL}{job_id}"

        return NormalizedJob(
            external_job_id=job_id,
            company_name=self.company_name,
            title=title,
            locations=locations,
            workplace_type=normalize_workplace_type(None, title, quals_text, desc_text),
            experience_range=extract_experience_range(quals_text, pref_text, desc_text),
            skills=extract_skills(title, quals_text, pref_text, resp_text, desc_text),
            apply_url=apply_url,
            posted_at=posted_at,
        )
