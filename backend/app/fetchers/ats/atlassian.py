from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_workplace_type,
    request_with_retry,
)
from app.schemas.job import RawJobPosting

_LIST_URL = (
    "https://wac-management-service--comp-prd.us-east-1.prod.public.atl-paas.net"
    "/release/en/company/careers/all-jobs/composition.json"
)
_DETAIL_URL_TMPL = (
    "https://wac-management-service--comp-prd.us-east-1.prod.public.atl-paas.net"
    "/release/en/company/careers/details/{job_id}/composition.json"
)


def _render_rich_text_node(node: Any) -> str:
    """Convert a Contentful Rich Text AST node to clean plain prose & bullet lines."""
    if not isinstance(node, dict):
        return ""
    ntype = str(node.get("nodeType") or "")
    children = node.get("content") or []

    if ntype == "text":
        return str(node.get("value") or "")
    if ntype == "hyperlink":
        return "".join(_render_rich_text_node(c) for c in children)
    if ntype == "list-item":
        inner = " ".join(
            part.strip()
            for part in (_render_rich_text_node(c) for c in children)
            if part and part.strip()
        )
        return f"• {inner}" if inner else ""
    if ntype in ("unordered-list", "ordered-list"):
        lines = [_render_rich_text_node(c) for c in children]
        return "\n".join(ln for ln in lines if ln.strip())
    if ntype.startswith("heading-"):
        inner = "".join(_render_rich_text_node(c) for c in children).strip()
        return f"\n{inner}" if inner else ""
    if ntype == "paragraph":
        return "".join(_render_rich_text_node(c) for c in children).strip()
    if ntype == "document":
        blocks = [_render_rich_text_node(c).strip() for c in children]
        return "\n\n".join(b for b in blocks if b)
    return "".join(_render_rich_text_node(c) for c in children)


def _extract_atlassian_description(detail_json: dict[str, Any]) -> str:
    """Locate the Contentful Rich Text job body inside an Atlassian detail composition JSON."""
    docs: list[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if obj.get("nodeType") == "document" and isinstance(obj.get("content"), list):
                rendered = _render_rich_text_node(obj).strip()
                if len(rendered) >= 120:
                    docs.append(rendered)
                return
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(detail_json.get("compositionApiResponse") or detail_json)
    return "\n\n".join(docs).strip()


def _iter_atlassian_listings(obj: Any):
    if isinstance(obj, dict):
        if "portalApplyUrls" in obj and "title" in obj and "locations" in obj:
            yield obj
            return
        for v in obj.values():
            yield from _iter_atlassian_listings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_atlassian_listings(item)


def _clean_atlassian_locations(raw_locs: list[Any]) -> list[str]:
    cities: list[str] = []
    seen: set[str] = set()
    for raw in raw_locs or []:
        s = str(raw or "").strip()
        low = s.lower()
        if not s:
            continue
        if "bengaluru" in low or "bangalore" in low:
            if "bengaluru" not in seen:
                seen.add("bengaluru")
                cities.append("Bengaluru")
        elif "remote" in low and ("india" in low or len(raw_locs) <= 2):
            if "remote" not in seen:
                seen.add("remote")
                cities.append("Remote")
        elif is_india_or_india_remote(s):
            part = s.split("-", 1)[0].strip()
            if part.lower() not in seen:
                seen.add(part.lower())
                cities.append(part)
    if not cities:
        cities.append("India")
    return cities


class AtlassianATSAdapter(BaseJobFetcher):
    """Atlassian Careers composition JSON adapter (`all-jobs/composition.json`)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 250,
    ) -> tuple[list[RawJobPosting], int | None]:
        resp = await request_with_retry(
            client,
            "GET",
            _LIST_URL,
            headers={**DEFAULT_HEADERS, "Accept": "application/json"},
            max_retries=1,
        )
        data = resp.json() or {}
        global_jobs = list(_iter_atlassian_listings(data))

        india_raw = [
            j
            for j in global_jobs
            if any(
                any(k in str(l).lower() for k in ("india", "bengaluru", "bangalore"))
                for l in (j.get("locations") or [])
            )
        ]

        sem = asyncio.Semaphore(6)
        effective = india_raw[:limit] if limit > 0 else india_raw

        async def _enrich(item: dict[str, Any]) -> RawJobPosting | None:
            ext_id = str(item.get("id") or "").strip()
            title = str(item.get("title") or "").strip()
            if not ext_id or not title:
                return None

            raw_locs = item.get("locations") or []
            locs = _clean_atlassian_locations(raw_locs)
            desc = ""
            async with sem:
                try:
                    rd = await request_with_retry(
                        client,
                        "GET",
                        _DETAIL_URL_TMPL.format(job_id=ext_id),
                        headers={**DEFAULT_HEADERS, "Accept": "application/json"},
                        max_retries=0,
                    )
                    if rd.status_code == 200:
                        desc = _extract_atlassian_description(rd.json() or {})
                except Exception:
                    desc = ""

            has_remote = any("remote" in str(l).lower() for l in raw_locs)
            workplace = normalize_workplace_type(
                "remote" if has_remote and "Bengaluru" not in locs else ("hybrid" if has_remote else None),
                title,
                *locs,
            )
            apply_url = f"https://www.atlassian.com/company/careers/details/{ext_id}"
            return RawJobPosting(
                external_job_id=ext_id,
                company_name=self.company_name,
                title=title,
                description=desc[:12000] if desc else None,
                locations=locs,
                workplace_type=workplace,
                apply_url=apply_url,
                posted_at=None,
            )

        enriched = await asyncio.gather(*(_enrich(j) for j in effective))
        jobs = [j for j in enriched if j is not None]
        self._last_portal_fetched_count = len(global_jobs)
        return jobs, len(india_raw)
