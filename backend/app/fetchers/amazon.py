import json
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


class AmazonFetcher(BaseCompanyFetcher):
    """Fetches active India jobs from Amazon Jobs public JSON search endpoint."""

    company_name = "Amazon"
    SEARCH_URL = "https://www.amazon.jobs/en/search.json"

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        jobs: list[NormalizedJob] = []
        seen_ids: set[str] = set()
        total_available: int | None = None
        offset = 0
        effective_limit = limit if limit > 0 else 5000
        page_size = min(effective_limit, 100)

        while len(jobs) < effective_limit:
            batch_limit = min(page_size, effective_limit - len(jobs))
            resp = await request_with_retry(
                client,
                "GET",
                self.SEARCH_URL,
                params={
                    "country": "IND",
                    "result_limit": batch_limit,
                    "offset": offset,
                    "sort": "recent",
                },
                headers=DEFAULT_HEADERS,
            )
            payload = resp.json()
            if total_available is None and isinstance(payload.get("hits"), int):
                total_available = payload["hits"]

            raw_jobs = payload.get("jobs", [])
            if not raw_jobs:
                break

            for raw in raw_jobs:
                normalized = self._normalize_job(raw)
                if normalized and normalized.external_job_id not in seen_ids:
                    seen_ids.add(normalized.external_job_id)
                    jobs.append(normalized)
                    if len(jobs) >= effective_limit:
                        break

            offset += len(raw_jobs)
            if len(raw_jobs) < batch_limit:
                break
            if total_available is not None and offset >= total_available:
                break

        return jobs, total_available

    def _normalize_job(self, raw: dict[str, Any]) -> NormalizedJob | None:
        ext_id = str(raw.get("id_icims") or raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not ext_id or not title:
            return None

        raw_locations: list[str] = []
        workplace_hint: str | None = None

        for loc_str in raw.get("locations") or []:
            if isinstance(loc_str, str) and loc_str.strip().startswith("{"):
                try:
                    loc_obj = json.loads(loc_str)
                    if str(loc_obj.get("type", "")).upper() == "VIRTUAL":
                        workplace_hint = "remote"
                    norm_loc = loc_obj.get("normalizedLocation") or loc_obj.get("location")
                    if norm_loc:
                        raw_locations.append(str(norm_loc))
                except json.JSONDecodeError:
                    raw_locations.append(loc_str)
            elif isinstance(loc_str, str):
                raw_locations.append(loc_str)

        if not raw_locations:
            fallback_loc = raw.get("normalized_location") or raw.get("location")
            if fallback_loc:
                raw_locations.append(str(fallback_loc))

        if str(raw.get("city", "")).strip().lower() == "virtual":
            workplace_hint = "remote"

        locations = normalize_india_locations(raw_locations, filter_to_india=True)
        if not locations:
            locations = ["India"]

        basic_quals = strip_html(raw.get("basic_qualifications"))
        pref_quals = strip_html(raw.get("preferred_qualifications"))
        desc_body = strip_html(raw.get("description") or raw.get("description_short"))
        full_sections = [p for p in (
            desc_body,
            f"Basic Qualifications\n{basic_quals}" if basic_quals else "",
            f"Preferred Qualifications\n{pref_quals}" if pref_quals else "",
        ) if p]
        full_description = "\n\n".join(full_sections).strip() or None

        job_path = raw.get("job_path") or f"/en/jobs/{ext_id}"
        apply_url = (
            job_path
            if str(job_path).startswith("http")
            else f"https://www.amazon.jobs{job_path}"
        )

        return NormalizedJob(
            external_job_id=ext_id,
            company_name=self.company_name,
            title=title,
            description=full_description[:12000] if full_description else None,
            locations=locations,
            workplace_type=normalize_workplace_type(workplace_hint, title, desc_body),
            experience_range=extract_experience_range(basic_quals, pref_quals, desc_body),
            skills=extract_skills(title, basic_quals, pref_quals, desc_body),
            apply_url=apply_url,
            posted_at=parse_date_to_iso(raw.get("posted_date")),
        )
