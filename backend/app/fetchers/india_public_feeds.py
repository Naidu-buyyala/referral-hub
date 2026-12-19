"""Free, no-API-key public job board feeds filtered strictly to India & India-remote roles."""
from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Any

import httpx

from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import RawJobPosting

logger = logging.getLogger(__name__)

_FEED_TIMEOUT = httpx.Timeout(12.0, connect=5.0)


def _stable_id(prefix: str, raw_id: str, url: str) -> str:
    base = raw_id.strip() or hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{base}"[:120]


class IndiaPublicFeedsAggregator:
    """Queries free public job APIs (Arbeitnow, Remotive, Himalayas, Jobicy).

    Emits `RawJobPosting` items so every job traverses `normalize_and_upsert_batch(...)`,
    `extract_experience_range(...)`, `is_india_or_india_remote(...)`, and automatic
    company discovery (`ensure_company` / `auto_create_company_if_missing`).
    """

    def __init__(self) -> None:
        self.company_name = "Public India Tech Feeds"

    async def _fetch_arbeitnow(
        self,
        client: httpx.AsyncClient,
        seen_keys: set[tuple[str, str]],
    ) -> list[RawJobPosting]:
        results: list[RawJobPosting] = []
        for page in (1, 2, 3):
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    "https://www.arbeitnow.com/api/job-board-api",
                    max_retries=1,
                    timeout=_FEED_TIMEOUT,
                    headers=DEFAULT_HEADERS,
                    params={"page": page},
                )
                payload = resp.json()
                items = payload.get("data") or []
            except Exception as exc:
                logger.warning("Arbeitnow page %s skipped: %s", page, exc)
                break

            if not items:
                break

            for item in items:
                comp_name = str(item.get("company_name") or "").strip()
                title = str(item.get("title") or "").strip()
                apply_url = str(item.get("url") or "").strip()
                if not comp_name or not title or not apply_url:
                    continue

                loc_raw = str(item.get("location") or "").strip()
                is_remote = bool(item.get("remote"))
                loc_hint = f"{loc_raw} {'Remote' if is_remote else ''}".strip()
                if not is_india_or_india_remote(loc_hint or title):
                    continue

                ext_id = _stable_id("arb", str(item.get("slug") or ""), apply_url)
                dedupe_key = (comp_name.lower(), ext_id)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)

                desc = strip_html(str(item.get("description") or ""))[:6000]
                locs = normalize_india_locations(
                    [loc_raw or ("Remote, India" if is_remote else "India")],
                    filter_to_india=True,
                )
                if not locs:
                    locs = ["Remote, India"] if is_remote else ["India"]

                results.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=comp_name[:120],
                        title=title[:500],
                        description=desc or None,
                        locations=locs,
                        workplace_type=normalize_workplace_type(
                            "Remote" if is_remote else None, title, loc_raw
                        ),
                        skills_hint=[str(t) for t in (item.get("tags") or [])[:8] if t],
                        apply_url=apply_url,
                        posted_at=parse_date_to_iso(item.get("created_at")),
                    )
                )
        return results

    async def _fetch_remotive(
        self,
        client: httpx.AsyncClient,
        seen_keys: set[tuple[str, str]],
    ) -> list[RawJobPosting]:
        results: list[RawJobPosting] = []
        try:
            resp = await request_with_retry(
                client,
                "GET",
                "https://remotive.com/api/remote-jobs",
                max_retries=1,
                timeout=_FEED_TIMEOUT,
                headers=DEFAULT_HEADERS,
                params={"limit": 250},
            )
            items = resp.json().get("jobs") or []
        except Exception as exc:
            logger.warning("Remotive feed skipped: %s", exc)
            return results

        for item in items:
            comp_name = str(item.get("company_name") or "").strip()
            title = str(item.get("title") or "").strip()
            apply_url = str(item.get("url") or "").strip()
            if not comp_name or not title or not apply_url:
                continue

            req_loc = str(item.get("candidate_required_location") or "").strip()
            if not is_india_or_india_remote(req_loc):
                continue

            ext_id = _stable_id("rem", str(item.get("id") or ""), apply_url)
            dedupe_key = (comp_name.lower(), ext_id)
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)

            desc = strip_html(str(item.get("description") or ""))[:6000]
            locs = normalize_india_locations([req_loc, "Remote, India"], filter_to_india=True)
            if not locs:
                locs = ["Remote, India"]

            results.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=comp_name[:120],
                    title=title[:500],
                    description=desc or None,
                    locations=locs,
                    workplace_type="Remote",
                    skills_hint=[str(t) for t in (item.get("tags") or [])[:8] if t],
                    apply_url=apply_url,
                    posted_at=parse_date_to_iso(item.get("publication_date")),
                )
            )
        return results

    async def _fetch_himalayas(
        self,
        client: httpx.AsyncClient,
        seen_keys: set[tuple[str, str]],
    ) -> list[RawJobPosting]:
        results: list[RawJobPosting] = []
        try:
            resp = await request_with_retry(
                client,
                "GET",
                "https://himalayas.app/jobs/api",
                max_retries=1,
                timeout=_FEED_TIMEOUT,
                headers=DEFAULT_HEADERS,
                params={"limit": 100},
            )
            items = resp.json().get("jobs") or []
        except Exception as exc:
            logger.warning("Himalayas feed skipped: %s", exc)
            return results

        for item in items:
            comp_name = str(item.get("companyName") or "").strip()
            title = str(item.get("title") or "").strip()
            apply_url = str(item.get("applicationLink") or item.get("guid") or "").strip()
            if not comp_name or not title or not apply_url:
                continue

            loc_list = item.get("locationRestrictions") or []
            if isinstance(loc_list, list):
                loc_str = ", ".join(str(x) for x in loc_list if x)
            else:
                loc_str = str(loc_list or "")
            # Empty locationRestrictions on Himalayas means worldwide remote
            if loc_str and not is_india_or_india_remote(loc_str):
                continue

            ext_id = _stable_id("him", str(item.get("guid") or ""), apply_url)
            dedupe_key = (comp_name.lower(), ext_id)
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)

            desc = strip_html(str(item.get("description") or item.get("excerpt") or ""))[:6000]
            locs = (
                normalize_india_locations([loc_str], filter_to_india=True)
                if loc_str
                else ["Remote, India"]
            ) or ["Remote, India"]

            results.append(
                RawJobPosting(
                    external_job_id=ext_id,
                    company_name=comp_name[:120],
                    title=title[:500],
                    description=desc or None,
                    locations=locs,
                    workplace_type="Remote",
                    skills_hint=[str(c) for c in (item.get("categories") or [])[:6] if c],
                    apply_url=apply_url,
                    posted_at=parse_date_to_iso(item.get("pubDate")),
                )
            )
        return results

    async def _fetch_jobicy(
        self,
        client: httpx.AsyncClient,
        seen_keys: set[tuple[str, str]],
    ) -> list[RawJobPosting]:
        results: list[RawJobPosting] = []
        for geo in ("apac", "anywhere"):
            try:
                resp = await request_with_retry(
                    client,
                    "GET",
                    "https://jobicy.com/api/v2/remote-jobs",
                    max_retries=1,
                    timeout=_FEED_TIMEOUT,
                    headers=DEFAULT_HEADERS,
                    params={"count": 50, "geo": geo},
                )
                items = resp.json().get("jobs") or []
            except Exception as exc:
                logger.warning("Jobicy (%s) feed skipped: %s", geo, exc)
                continue

            for item in items:
                comp_name = str(item.get("companyName") or "").strip()
                title = str(item.get("jobTitle") or "").strip()
                apply_url = str(item.get("url") or "").strip()
                if not comp_name or not title or not apply_url:
                    continue

                geo_raw = str(item.get("jobGeo") or "").strip()
                if not is_india_or_india_remote(geo_raw or geo):
                    continue

                ext_id = _stable_id("jby", str(item.get("id") or ""), apply_url)
                dedupe_key = (comp_name.lower(), ext_id)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)

                desc = strip_html(str(item.get("jobDescription") or item.get("jobExcerpt") or ""))[:6000]
                locs = normalize_india_locations([geo_raw, "Remote, India"], filter_to_india=True)
                if not locs:
                    locs = ["Remote, India"]

                results.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=comp_name[:120],
                        title=title[:500],
                        description=desc or None,
                        locations=locs,
                        workplace_type=normalize_workplace_type(
                            str(item.get("jobType") or "Remote"), title, geo_raw
                        ),
                        apply_url=apply_url,
                        posted_at=parse_date_to_iso(item.get("pubDate")),
                    )
                )
        return results

    async def fetch_jobs(self, client: httpx.AsyncClient) -> list[RawJobPosting]:
        """Fetch public India & India-remote feeds concurrently with zero API keys."""
        seen_keys: set[tuple[str, str]] = set()
        batches = await asyncio.gather(
            self._fetch_arbeitnow(client, seen_keys),
            self._fetch_remotive(client, seen_keys),
            self._fetch_himalayas(client, seen_keys),
            self._fetch_jobicy(client, seen_keys),
            return_exceptions=True,
        )
        merged: list[RawJobPosting] = []
        for batch in batches:
            if isinstance(batch, list):
                merged.extend(batch)
        return merged
