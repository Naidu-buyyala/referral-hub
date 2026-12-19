from __future__ import annotations

import re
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

_INDIA_CITY_RE = re.compile(
    r"\b(?:India|Bengaluru|Bangalore|Hyderabad|Pune|Mumbai|Chennai|Gurugram|Gurgaon|Noida|Delhi|Kolkata|Ahmedabad|Coimbatore|Kochi|Jaipur|Indore|Chandigarh|Nagpur|Vadodara|Visakhapatnam)\b",
    re.IGNORECASE,
)


class SuccessFactorsATSAdapter(BaseJobFetcher):
    """Universal SAP SuccessFactors RMK RSS adapter (`https://{host}/services/rss/job/`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        raw = str(config.ats_board_token or config.ats_config.get("board_token") or "").strip()
        self.host = raw.replace("https://", "").replace("http://", "").split("/")[0].strip().lower()

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        url = f"https://{self.host}/services/rss/job/"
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
            raw_title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or it.findtext("guid") or "").strip()
            if not raw_title or not link:
                continue

            m = re.search(r"\(([^()]+)\)\s*$", raw_title)
            loc_hint = m.group(1).strip() if m else ""
            if not (
                (loc_hint and is_india_or_india_remote(loc_hint))
                or _INDIA_CITY_RE.search(raw_title)
            ):
                continue

            india_matched += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            title = raw_title[: m.start()].strip() if (m and is_india_or_india_remote(loc_hint)) else raw_title
            desc_clean = clean_html_preserving_formatting(it.findtext("description") or "")
            raw_locs = [loc_hint] if (loc_hint and is_india_or_india_remote(loc_hint)) else ["India"]
            locs = normalize_india_locations(raw_locs, filter_to_india=True)
            workplace = normalize_workplace_type(None, loc_hint, title, desc_clean[:400])
            posted_at = parse_date_to_iso(it.findtext("pubDate"))
            ext_id = re.sub(r"[^a-zA-Z0-9_-]", "", link.rstrip("/").split("/")[-1])[:100] or str(abs(hash(link)))

            jobs.append(
                RawJobPosting(
                    external_job_id=ext_id,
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
