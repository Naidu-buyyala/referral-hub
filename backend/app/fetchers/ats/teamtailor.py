from __future__ import annotations

import xml.etree.ElementTree as ET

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


class TeamtailorATSAdapter(BaseJobFetcher):
    """Universal Teamtailor public RSS adapter (`https://{slug}.teamtailor.com/jobs.rss`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.board_token = str(
            config.ats_board_token or config.ats_config.get("board_token") or config.slug
        ).strip()

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        url = f"https://{self.board_token}.teamtailor.com/jobs.rss"
        response = await request_with_retry(
            client,
            "GET",
            url,
            headers={**DEFAULT_HEADERS, "Accept": "application/rss+xml,application/xml,*/*"},
            max_retries=1,
        )
        root = ET.fromstring(response.text)
        items = root.findall(".//item")
        self._last_portal_fetched_count = len(items)

        jobs: list[RawJobPosting] = []
        india_matched = 0

        for it in items:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            guid = (it.findtext("guid") or link).strip()
            if not title or not link:
                continue

            loc_parts: list[str] = []
            remote_status = ""
            for el in it.iter():
                tg = el.tag.split("}")[-1].lower()
                if tg in ("city", "country") and el.text and el.text.strip():
                    loc_parts.append(el.text.strip())
                elif tg == "remotestatus" and el.text:
                    remote_status = el.text.strip().lower()
            loc_str = ", ".join(dict.fromkeys(loc_parts))
            if not loc_str or not is_india_or_india_remote(loc_str):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            desc_clean = clean_html_preserving_formatting(it.findtext("description") or "")
            locs = normalize_india_locations([loc_str], filter_to_india=True)
            workplace = normalize_workplace_type(
                "remote" if "remote" in remote_status else ("hybrid" if "hybrid" in remote_status else None),
                loc_str,
                title,
                desc_clean[:400],
            )
            posted_at = parse_date_to_iso(it.findtext("pubDate"))

            jobs.append(
                RawJobPosting(
                    external_job_id=guid[:120],
                    company_name=self.company_name,
                    title=title,
                    description=desc_clean[:12000] if desc_clean else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    apply_url=link,
                    posted_at=posted_at,
                )
            )

        return jobs, india_matched
