"""Slow, memory-safe headless Playwright worker for WAF-blocked Workday tenants.

Strictly handles companies with `ats_type == "playwright_workday"`.
Runs with concurrency=1, 3-5s polite delay between companies, real desktop User-Agent,
and 30s navigation timeout. Zero-leak `finally:` teardown for Chromium contexts.
"""
from __future__ import annotations

import asyncio
import logging
import random
import re
import time
from datetime import datetime, timezone
from typing import Any

from app.config.companies_registry import CompanyConfig, load_companies_registry
from app.db.session import AsyncSessionLocal
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import (
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
)
from app.schemas.job import CompanyTelemetry, RawJobPosting, SyncSummary
from app.services.job_ingestion_service import normalize_and_upsert_batch, sync_registry_to_db

logger = logging.getLogger(__name__)

DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
NAV_TIMEOUT_MS = 30_000
POLITE_DELAY_RANGE = (3.0, 5.0)
MAX_PAGES_PER_COMPANY = 10
PAGE_SIZE = 20


def _derive_workday_params(cfg: CompanyConfig) -> tuple[str, str, str, str, list[str]]:
    """Return `(host, tenant, site, search_text, locations_facet)` for a Workday company."""
    sc = cfg.stage_a_config or cfg.ats_config or {}
    host = str(sc.get("host") or "").strip()
    tenant = str(sc.get("tenant") or "").strip()
    site = str(sc.get("site") or "").strip()
    search_text = str(sc.get("search_text") if sc.get("search_text") is not None else "India")
    raw_facet = sc.get("locations_facet") or []
    locations_facet = [str(x).strip() for x in raw_facet if str(x).strip()]

    if not (host and tenant and site):
        url = cfg.career_portal_url or ""
        m = re.search(r"https?://([^/]+)/([^/?#]+)", url)
        if m and "myworkdayjobs.com" in m.group(1).lower():
            host = host or m.group(1)
            tenant = tenant or host.split(".", 1)[0]
            site = site or m.group(2)

    return host, tenant, site, search_text, locations_facet


def _parse_workday_posting(
    item: dict[str, Any],
    *,
    company_name: str,
    host: str,
    site: str,
    default_india: bool = False,
) -> RawJobPosting | None:
    title = str(item.get("title") or "").strip()
    ext_path = str(item.get("externalPath") or "").strip()
    if not title or not ext_path:
        return None

    loc_text = str(item.get("locationsText") or "").strip()
    bullet_fields = item.get("bulletFields") or []
    bullet_locs = [str(b).strip() for b in bullet_fields if isinstance(b, str) and b.strip()]
    candidate_locs = [l for l in (loc_text, *bullet_locs) if l]

    if not default_india and not any(is_india_or_india_remote(l) for l in candidate_locs):
        return None

    ext_id = ext_path.rstrip("/").rsplit("/", 1)[-1]
    if not ext_id:
        ext_id = ext_path
    if len(ext_id) > 120:
        import hashlib
        digest = hashlib.sha1(ext_id.encode("utf-8")).hexdigest()[:12]
        ext_id = f"{ext_id[:107]}-{digest}"

    apply_url = f"https://{host}/en-US/{site}{ext_path}"
    locs = [
        l[:120]
        for l in (
            normalize_india_locations(candidate_locs, filter_to_india=True)
            if candidate_locs
            else ["India"]
        )
        if l
    ]
    workplace = normalize_workplace_type(None, loc_text, title)
    posted_raw = str(item.get("postedOn") or "").strip() or None
    posted_at = parse_date_to_iso(posted_raw) if posted_raw else None

    return RawJobPosting(
        external_job_id=ext_id[:128],
        company_name=company_name,
        title=title[:500],
        description=None,  # Hydrated on-demand later to stay fast & memory-safe
        locations=locs or ["India"],
        workplace_type=workplace,
        apply_url=apply_url,
        posted_at=posted_at,
        raw_metadata={
            "source": "playwright_workday",
            "posted_on_raw": posted_raw or "",
        },
    )


async def fetch_workday_company_via_playwright(
    browser: Any,
    cfg: CompanyConfig,
    *,
    limit: int = 200,
) -> tuple[list[RawJobPosting], CompanyTelemetry]:
    """Fetch India openings for one Workday tenant inside a fresh Chromium context."""
    started = time.perf_counter()
    host, tenant, site, search_text, locations_facet = _derive_workday_params(cfg)
    if not (host and tenant and site):
        return [], CompanyTelemetry(
            company=cfg.name,
            status="error",
            jobs_fetched=0,
            fetched=0,
            india_matched=0,
            total_available=None,
            latency_ms=0,
            error_message="Missing Workday host/tenant/site configuration",
        )

    careers_url = f"https://{host}/en-US/{site}"
    if locations_facet:
        careers_url += f"?locations={locations_facet[0]}"
    cxs_path = f"/wday/cxs/{tenant}/{site}/jobs"

    context = None
    jobs: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    total_available: int | None = None
    total_fetched = 0
    error_msg: str | None = None

    try:
        context = await browser.new_context(
            user_agent=DESKTOP_USER_AGENT,
            locale="en-US",
            viewport={"width": 1366, "height": 900},
        )
        page = await context.new_page()
        page.set_default_timeout(NAV_TIMEOUT_MS)

        # Navigate so Workday sets session cookies & passes TLS/WAF checks
        await page.goto(careers_url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
        # Brief settle for cookies/JS initialization
        await page.wait_for_timeout(2000)

        # Primary strategy: execute CXS POST inside the browser context
        api_ok = False
        offset = 0
        for _ in range(MAX_PAGES_PER_COMPANY):
            applied_facets: dict[str, list[str]] = {}
            if locations_facet:
                applied_facets["locations"] = locations_facet
            payload = {
                "appliedFacets": applied_facets,
                "limit": PAGE_SIZE,
                "offset": offset,
                "searchText": search_text,
            }
            result = await page.evaluate(
                """async ({ url, body }) => {
                    try {
                        const res = await fetch(url, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
                            body: JSON.stringify(body),
                            credentials: 'include'
                        });
                        const text = await res.text();
                        return { status: res.status, text };
                    } catch (err) {
                        return { status: 0, text: String(err) };
                    }
                }""",
                {"url": cxs_path, "body": payload},
            )
            status_code = int(result.get("status") or 0)
            body_text = str(result.get("text") or "")
            if status_code != 200 or not body_text.lstrip().startswith("{"):
                if offset == 0:
                    error_msg = f"CXS in-browser fetch returned HTTP {status_code}"
                break

            import json as _json
            data = _json.loads(body_text)
            api_ok = True
            if total_available is None and isinstance(data.get("total"), int):
                total_available = data["total"]
            postings = data.get("jobPostings") or []
            if not postings:
                break
            total_fetched += len(postings)
            for item in postings:
                parsed = _parse_workday_posting(
                    item,
                    company_name=cfg.name,
                    host=host,
                    site=site,
                    default_india=bool(locations_facet),
                )
                if parsed and parsed.external_job_id not in seen_ids:
                    seen_ids.add(parsed.external_job_id)
                    jobs.append(parsed)
                    if limit > 0 and len(jobs) >= limit:
                        break
            if limit > 0 and len(jobs) >= limit:
                break
            offset += PAGE_SIZE
            if total_available is not None and offset >= total_available:
                break
            await page.wait_for_timeout(random.randint(700, 1300))

        # Fallback strategy: parse rendered DOM job cards if CXS API call failed
        if not api_ok:
            try:
                await page.wait_for_selector("a[data-automation-id='jobTitle']", timeout=8000)
            except Exception:
                pass
            dom_cards = await page.evaluate(
                """() => Array.from(document.querySelectorAll("a[data-automation-id='jobTitle']")).map(a => {
                    const card = a.closest("li") || a.parentElement?.parentElement;
                    const loc = card?.querySelector("[data-automation-id='locations'] dd, [data-automation-id='locations']")?.textContent?.trim() || "";
                    const posted = card?.querySelector("[data-automation-id='postedOn'] dd, [data-automation-id='postedOn']")?.textContent?.trim() || "";
                    return { title: (a.textContent || "").trim(), href: a.getAttribute("href") || "", location: loc, posted };
                })"""
            )
            total_fetched = len(dom_cards or [])
            for card in dom_cards or []:
                href = str(card.get("href") or "").strip()
                title = str(card.get("title") or "").strip()
                if not title or not href:
                    continue
                loc_str = str(card.get("location") or "").strip()
                if not locations_facet and loc_str and not is_india_or_india_remote(loc_str):
                    continue
                ext_id = href.rstrip("/").rsplit("/", 1)[-1]
                if len(ext_id) > 120:
                    import hashlib
                    digest = hashlib.sha1(ext_id.encode("utf-8")).hexdigest()[:12]
                    ext_id = f"{ext_id[:107]}-{digest}"
                if ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)
                full_url = href if href.startswith("http") else f"https://{host}{href}"
                locs = [
                    l[:120]
                    for l in (
                        normalize_india_locations([loc_str], filter_to_india=True)
                        if loc_str
                        else ["India"]
                    )
                    if l
                ]
                jobs.append(
                    RawJobPosting(
                        external_job_id=ext_id[:128],
                        company_name=cfg.name,
                        title=title[:500],
                        description=None,
                        locations=locs or ["India"],
                        workplace_type=normalize_workplace_type(None, loc_str, title),
                        apply_url=full_url,
                        posted_at=parse_date_to_iso(card.get("posted") or None),
                        raw_metadata={"source": "playwright_workday_dom"},
                    )
                )
            if jobs:
                error_msg = None

    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
    finally:
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass

    latency_ms = int((time.perf_counter() - started) * 1000)
    if jobs:
        status = "success"
        final_msg = None
    elif error_msg:
        status = "error"
        final_msg = error_msg
    else:
        status = "partial"
        final_msg = f"No active India openings — Fetched {total_fetched} jobs via Playwright"

    return jobs, CompanyTelemetry(
        company=cfg.name,
        status=status,
        jobs_fetched=len(jobs),
        fetched=total_fetched,
        india_matched=len(jobs),
        total_available=total_available,
        latency_ms=latency_ms,
        error_message=final_msg,
    )


async def sync_playwright_workday_companies(
    *,
    company_slug: str | None = None,
    limit_per_company: int = 200,
) -> tuple[list[CompanyTelemetry], SyncSummary | None]:
    """Run sequential (concurrency=1) Playwright sync for `playwright_workday` companies."""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: pip install playwright && python -m playwright install chromium"
        ) from exc

    all_cfgs = load_companies_registry(scope="all_india")
    if company_slug:
        slug_clean = company_slug.strip().lower()
        targets = [c for c in all_cfgs if c.slug == slug_clean]
    else:
        targets = [c for c in all_cfgs if (c.ats_type or "").lower() == "playwright_workday"]

    if not targets:
        return [], None

    all_jobs: list[RawJobPosting] = []
    telemetry: list[CompanyTelemetry] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        try:
            for idx, cfg in enumerate(targets):
                if idx > 0:
                    await asyncio.sleep(random.uniform(*POLITE_DELAY_RANGE))
                logger.info("Playwright Workday sync [%d/%d]: %s", idx + 1, len(targets), cfg.name)
                jobs, tel = await fetch_workday_company_via_playwright(
                    browser, cfg, limit=limit_per_company
                )
                all_jobs.extend(jobs)
                telemetry.append(tel)
        finally:
            await browser.close()

    async with AsyncSessionLocal() as session:
        await sync_registry_to_db(session)
        summary = await normalize_and_upsert_batch(
            session,
            all_jobs,
            telemetry,
            mark_missing_inactive=False,
        )
        await session.commit()

    return telemetry, summary
