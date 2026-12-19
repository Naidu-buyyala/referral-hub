"""Audit all seeded/DB companies' ATS endpoints concurrently and persist diagnostics.

Usage:
    python -m app.scripts.audit_ats_companies
    python -m app.scripts.audit_ats_companies --deactivate-dead
"""
from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select

from app.db.models import Company
from app.db.session import AsyncSessionLocal, engine
from app.fetchers.location_filter import is_india_location
from app.fetchers.utils import DEFAULT_HEADERS
from app.services.ats_sync_service import (
    _parse_workday_coordinates,
    detect_ats_from_url,
    format_ats_http_error,
)
from app.services.job_ingestion_service import sync_registry_to_db

_AUDIT_TIMEOUT = httpx.Timeout(8.0, connect=4.0)
_CONCURRENCY = 10


@dataclass(slots=True)
class AuditOutcome:
    company_id: Any
    name: str
    slug: str
    ats_type: str
    ats_slug: str | None
    category: str  # "ats_india_ok" | "ats_zero_india" | "html_portal" | "http_404" | "http_403" | "timeout" | "error"
    sync_status: str
    message: str
    total_global: int = 0
    india_matched: int = 0
    is_dead: bool = False


async def _probe_single_company(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    company: Company,
) -> AuditOutcome:
    ats_type = (company.ats_type or "").strip().lower()
    ats_slug = (company.ats_slug or "").strip() or None
    portal_url = (company.career_portal_url or "").strip()

    if (not ats_type or ats_type == "ai_scout") and portal_url:
        det_type, det_slug = detect_ats_from_url(portal_url)
        if det_type != "manual":
            ats_type = det_type
            ats_slug = ats_slug or det_slug

    async with sem:
        try:
            if ats_type == "greenhouse" and ats_slug:
                url = f"https://boards-api.greenhouse.io/v1/boards/{ats_slug}/jobs"
                resp = await client.get(url, headers=DEFAULT_HEADERS)
                resp.raise_for_status()
                raw_jobs = (resp.json() or {}).get("jobs") or []
                total_global = len(raw_jobs)
                india_cnt = sum(
                    1
                    for j in raw_jobs
                    if is_india_location(str((j.get("location") or {}).get("name") or ""))
                )
                return _build_json_outcome(company, ats_type, ats_slug, total_global, india_cnt)

            if ats_type == "lever" and ats_slug:
                url = f"https://api.lever.co/v0/postings/{ats_slug}?mode=json"
                resp = await client.get(url, headers=DEFAULT_HEADERS)
                resp.raise_for_status()
                raw_jobs = resp.json() if isinstance(resp.json(), list) else []
                total_global = len(raw_jobs)
                india_cnt = 0
                for j in raw_jobs:
                    cats = j.get("categories") or {}
                    locs = [str(cats.get("location") or "")] + [
                        str(x) for x in (cats.get("allLocations") or [])
                    ]
                    if any(is_india_location(l) for l in locs if l):
                        india_cnt += 1
                return _build_json_outcome(company, ats_type, ats_slug, total_global, india_cnt)

            if ats_type == "smartrecruiters" and ats_slug:
                url = f"https://api.smartrecruiters.com/v1/companies/{ats_slug}/postings"
                resp = await client.get(
                    url, params={"limit": 100, "offset": 0}, headers=DEFAULT_HEADERS
                )
                resp.raise_for_status()
                payload = resp.json() or {}
                content = payload.get("content") or []
                total_global = int(payload.get("totalFound") or len(content))
                india_cnt = 0
                for j in content:
                    loc = j.get("location") or {}
                    country = str(loc.get("country") or "").strip().lower()
                    loc_str = str(
                        loc.get("fullLocation")
                        or ", ".join(p for p in (loc.get("city"), loc.get("region"), country) if p)
                    )
                    if country == "in" or is_india_location(loc_str):
                        india_cnt += 1
                return _build_json_outcome(company, ats_type, ats_slug, total_global, india_cnt)

            if ats_type == "ashby" and ats_slug:
                url = f"https://api.ashbyhq.com/posting-api/job-board/{ats_slug}"
                resp = await client.get(url, headers=DEFAULT_HEADERS)
                resp.raise_for_status()
                raw_jobs = (resp.json() or {}).get("jobs") or []
                total_global = len(raw_jobs)
                india_cnt = sum(
                    1 for j in raw_jobs if is_india_location(str(j.get("location") or ""))
                )
                return _build_json_outcome(company, ats_type, ats_slug, total_global, india_cnt)

            if ats_type == "workday" and (ats_slug or "myworkdayjobs.com" in portal_url.lower()):
                host, tenant, site = _parse_workday_coordinates(ats_slug or "", portal_url)
                api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
                headers = {
                    **DEFAULT_HEADERS,
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "Origin": f"https://{host}",
                    "Referer": f"https://{host}/en-US/{site}",
                }
                resp = await client.post(
                    api_url,
                    headers=headers,
                    json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "India"},
                )
                resp.raise_for_status()
                data = resp.json() or {}
                postings = data.get("jobPostings") or []
                total_global = int(data.get("total") or len(postings))
                india_cnt = sum(
                    1
                    for j in postings
                    if is_india_location(str(j.get("locationsText") or ""))
                )
                return _build_json_outcome(company, ats_type, ats_slug, total_global, india_cnt)

            if ats_type == "amazon":
                url = "https://www.amazon.jobs/en/search.json?country=IND&result_limit=20"
                resp = await client.get(url, headers=DEFAULT_HEADERS)
                resp.raise_for_status()
                data = resp.json() or {}
                total_hits = int(data.get("hits") or len(data.get("jobs") or []))
                return _build_json_outcome(company, ats_type, ats_slug, total_hits, total_hits)

            # Fallback: probe HTML career URL cleanly to detect 404/403/timeout vs HTML-only portal
            if not portal_url:
                return AuditOutcome(
                    company_id=company.id,
                    name=company.name,
                    slug=company.slug,
                    ats_type=ats_type or "manual",
                    ats_slug=ats_slug,
                    category="error",
                    sync_status="partial",
                    message="No careers_url or ATS feed configured — add direct ATS URL in /admin",
                    is_dead=False,
                )
            resp = await client.get(portal_url, headers=DEFAULT_HEADERS)
            resp.raise_for_status()
            return AuditOutcome(
                company_id=company.id,
                name=company.name,
                slug=company.slug,
                ats_type=ats_type or "ai_scout",
                ats_slug=ats_slug,
                category="html_portal",
                sync_status="partial",
                message=f"HTTP 200 HTML portal ({portal_url}) — assign direct ATS slug/URL for JSON sync",
                is_dead=False,
            )

        except (httpx.TimeoutException, asyncio.TimeoutError):
            return AuditOutcome(
                company_id=company.id,
                name=company.name,
                slug=company.slug,
                ats_type=ats_type or "manual",
                ats_slug=ats_slug,
                category="timeout",
                sync_status="error",
                message="Timeout after 8s",
                is_dead=False,
            )
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            msg = format_ats_http_error(exc, portal_url)
            cat = "http_404" if code == 404 else ("http_403" if code == 403 else "error")
            return AuditOutcome(
                company_id=company.id,
                name=company.name,
                slug=company.slug,
                ats_type=ats_type or "manual",
                ats_slug=ats_slug,
                category=cat,
                sync_status="error",
                message=msg,
                is_dead=(code in (404, 410)),
            )
        except Exception as exc:
            msg = format_ats_http_error(exc, portal_url)
            return AuditOutcome(
                company_id=company.id,
                name=company.name,
                slug=company.slug,
                ats_type=ats_type or "manual",
                ats_slug=ats_slug,
                category="error",
                sync_status="error",
                message=msg,
                is_dead=False,
            )


def _build_json_outcome(
    company: Company,
    ats_type: str,
    ats_slug: str | None,
    total_global: int,
    india_cnt: int,
) -> AuditOutcome:
    if india_cnt > 0:
        return AuditOutcome(
            company_id=company.id,
            name=company.name,
            slug=company.slug,
            ats_type=ats_type,
            ats_slug=ats_slug,
            category="ats_india_ok",
            sync_status="success",
            message=f"HTTP 200 — Fetched {total_global} jobs; {india_cnt} matched India",
            total_global=total_global,
            india_matched=india_cnt,
        )
    return AuditOutcome(
        company_id=company.id,
        name=company.name,
        slug=company.slug,
        ats_type=ats_type,
        ats_slug=ats_slug,
        category="ats_zero_india",
        sync_status="partial",
        message=f"No active India openings — Fetched {total_global} jobs; 0 matched India",
        total_global=total_global,
        india_matched=0,
    )


async def run_audit(deactivate_dead: bool = False) -> None:
    async with AsyncSessionLocal() as db:
        await sync_registry_to_db(db)
        companies = (await db.execute(select(Company).order_by(Company.name.asc()))).scalars().all()

        sem = asyncio.Semaphore(_CONCURRENCY)
        async with httpx.AsyncClient(timeout=_AUDIT_TIMEOUT, follow_redirects=True) as client:
            outcomes = await asyncio.gather(
                *(_probe_single_company(client, sem, comp) for comp in companies)
            )

        now = datetime.now(timezone.utc)
        by_cid = {o.company_id: o for o in outcomes}
        for comp in companies:
            out = by_cid[comp.id]
            comp.last_sync_status = out.sync_status
            comp.last_sync_message = out.message
            if out.category in {"ats_india_ok", "ats_zero_india"}:
                comp.last_synced_at = now
            if deactivate_dead and out.is_dead:
                comp.is_active = False
        await db.commit()

    await engine.dispose()

    counts: dict[str, int] = {}
    for o in outcomes:
        counts[o.category] = counts.get(o.category, 0) + 1

    print(f"\n=== ReferHub ATS Company Audit ({len(outcomes)} companies) ===")
    print(f"  HTTP 200 (India jobs found) : {counts.get('ats_india_ok', 0)}")
    print(f"  HTTP 200 (0 India jobs)     : {counts.get('ats_zero_india', 0)}")
    print(f"  HTML-only (no ATS slug)     : {counts.get('html_portal', 0)}")
    print(f"  HTTP 404 (broken slug/URL)  : {counts.get('http_404', 0)}")
    print(f"  HTTP 403 (WAF/blocked)      : {counts.get('http_403', 0)}")
    print(f"  Timeouts (>8s)              : {counts.get('timeout', 0)}")
    print(f"  Other connection errors     : {counts.get('error', 0)}")

    ok_rows = sorted(
        (o for o in outcomes if o.category == "ats_india_ok"),
        key=lambda x: -x.india_matched,
    )
    if ok_rows:
        print("\nTop Verified ATS Companies Returning Live India Openings:")
        for o in ok_rows[:25]:
            print(f"  [200] {o.name:<24} ({o.ats_type}:{o.ats_slug}) -> {o.india_matched} India / {o.total_global} total")

    broken_rows = [o for o in outcomes if o.category == "http_404"]
    if broken_rows:
        print(f"\nBroken Slugs / URLs (HTTP 404) [{len(broken_rows)}]:")
        for o in broken_rows[:30]:
            print(f"  [404] {o.name:<24} ({o.ats_type}:{o.ats_slug}) -> {o.message}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit all company ATS feeds concurrently.")
    parser.add_argument(
        "--deactivate-dead",
        action="store_true",
        help="Pause companies returning HTTP 404/410 in PostgreSQL.",
    )
    args = parser.parse_args()
    asyncio.run(run_audit(deactivate_dead=args.deactivate_dead))


if __name__ == "__main__":
    main()
