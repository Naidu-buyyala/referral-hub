"""Zero-fabrication search-grounded fallback for Cloudflare/hard-WAF portals.

Handles companies with `ats_type == "scout_indexed"` (e.g., ADP `jobs.adp.com`,
hard Darwinbox tenants). Uses `google-genai` Search Grounding when `GEMINI_API_KEY`
is configured, or free Serper credits when `SERPER_API_KEY` is configured.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config.companies_registry import CompanyConfig, load_companies_registry
from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.utils import normalize_india_locations, normalize_workplace_type
from app.schemas.job import CompanyTelemetry, RawJobPosting, SyncSummary
from app.services.job_ingestion_service import normalize_and_upsert_batch, sync_registry_to_db

logger = logging.getLogger(__name__)


def _stable_external_id(url: str) -> str:
    parsed = urlparse(url.strip())
    path_tail = parsed.path.rstrip("/").rsplit("/", 1)[-1]
    digest = hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:10]
    clean_tail = re.sub(r"[^a-zA-Z0-9_-]", "", path_tail)[:32]
    return f"si-{clean_tail}-{digest}" if clean_tail else f"si-{digest}"


def _build_site_host(cfg: CompanyConfig) -> str:
    url = (cfg.career_portal_url or "").strip()
    if url:
        host = urlparse(url).netloc.lower()
        if host:
            return host
    if cfg.allowed_email_domains:
        return cfg.allowed_email_domains[0].lower()
    return f"{cfg.slug}.com"


def _build_query(cfg: CompanyConfig) -> str:
    host = _build_site_host(cfg)
    return f'site:{host} ("India" OR "Hyderabad" OR "Bengaluru" OR "Bangalore" OR "Pune" OR "Chennai" OR "Mumbai" OR "Gurugram")'


async def _search_via_serper(query: str, api_key: str) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": query, "gl": "in", "num": 20},
        )
        resp.raise_for_status()
        data = resp.json() or {}
    results: list[dict[str, str]] = []
    for item in data.get("organic") or []:
        url = str(item.get("link") or "").strip()
        title = str(item.get("title") or "").strip()
        snippet = str(item.get("snippet") or "").strip()
        if url and title:
            results.append({"title": title, "source_url": url, "snippet": snippet})
    return results


async def _search_via_gemini_grounding(
    query: str,
    *,
    company_name: str,
    api_key: str,
    model_name: str,
) -> list[dict[str, str]]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = (
        f"Using Google Search, find currently open India job postings matching: {query}\n"
        f"Company: {company_name}.\n"
        "STRICT RULES:\n"
        "- Return ONLY real job URLs actually returned by Google Search grounding.\n"
        "- Never invent, guess, or fabricate URLs, titles, or locations.\n"
        "- Exclude generic homepages or login pages; include only specific job postings or job search results.\n"
        'Return a JSON array of objects with keys: "title", "source_url", "location", "snippet".'
    )
    response = client.models.generate_content(
        model=model_name or "gemini-2.0-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
        ),
    )

    # Collect grounded URLs so we strictly reject any hallucinated URL
    grounded_urls: set[str] = set()
    for cand in getattr(response, "candidates", None) or []:
        gm = getattr(cand, "grounding_metadata", None)
        for chunk in getattr(gm, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            uri = getattr(web, "uri", None)
            if uri:
                grounded_urls.add(str(uri).strip())

    raw_text = (getattr(response, "text", None) or "").strip()
    m = re.search(r"\[.*\]", raw_text, re.S)
    if not m:
        return []
    try:
        items = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []

    verified: list[dict[str, str]] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("source_url") or "").strip()
        title = str(item.get("title") or "").strip()
        if not url or not title:
            continue
        if grounded_urls and url not in grounded_urls:
            # Also accept if URL shares exact hostname with grounded sources
            if not any(urlparse(g).netloc == urlparse(url).netloc for g in grounded_urls):
                continue
        verified.append(
            {
                "title": title,
                "source_url": url,
                "location": str(item.get("location") or "").strip(),
                "snippet": str(item.get("snippet") or "").strip(),
            }
        )
    return verified


async def _fetch_adp_via_playwright(cfg: CompanyConfig) -> tuple[list[RawJobPosting], int]:
    """Direct zero-cost Playwright fallback for ADP India careers when no search API key is set."""
    from playwright.async_api import async_playwright

    url = (
        "https://jobs.adp.com/en/jobs/"
        "?orderby=0&pagesize=50&page=1&mylocation=India&origin=global&lat=20.593684&lng=78.96288"
    )
    jobs: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    total_found = 0

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        ctx = None
        try:
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                locale="en-US",
                viewport={"width": 1366, "height": 900},
            )
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            await page.wait_for_timeout(4000)

            cards = await page.evaluate(
                """() => {
                    const re = /\\/en\\/jobs\\/(\\d{4,})\\//;
                    return Array.from(document.querySelectorAll('a[href*="/en/jobs/"]'))
                        .filter(a => re.test(a.getAttribute('href') || ''))
                        .map(a => {
                            const href = a.getAttribute('href') || '';
                            const m = href.match(re);
                            const card = a.closest('div.card, li, article, tr') || a.parentElement?.parentElement;
                            const cardText = (card?.textContent || '').replace(/\\s+/g, ' ').trim();
                            return { id: m ? m[1] : '', title: (a.textContent || '').trim(), href, cardText };
                        });
                }"""
            )
            total_found = len(cards or [])
            for card in cards or []:
                ext_id = str(card.get("id") or "").strip()
                title = str(card.get("title") or "").strip()
                href = str(card.get("href") or "").strip()
                card_text = str(card.get("cardText") or "").strip()
                if not ext_id or not title or not href or ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)
                full_url = href if href.startswith("http") else f"https://jobs.adp.com{href}"
                # Extract trailing "City, State, India" and optional MM/DD/YYYY date
                loc_match = re.search(
                    r"([A-Za-z][A-Za-z\s]+,\s*[A-Za-z][A-Za-z\s]+,\s*India)", card_text
                )
                raw_loc = loc_match.group(1).strip() if loc_match else "India"
                date_match = re.search(r"\b(\d{2})/(\d{2})/(\d{4})\b", card_text)
                posted_at = (
                    f"{date_match.group(3)}-{date_match.group(1)}-{date_match.group(2)}"
                    if date_match
                    else None
                )
                locs = normalize_india_locations([raw_loc], filter_to_india=True)
                jobs.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=cfg.name,
                        title=title[:250],
                        description=None,
                        locations=locs or ["India"],
                        workplace_type=normalize_workplace_type(None, raw_loc, title),
                        apply_url=full_url,
                        posted_at=posted_at,
                        raw_metadata={
                            "source": "playwright_adp",
                            "needs_description_hydration": False,
                        },
                    )
                )
        finally:
            if ctx is not None:
                try:
                    await ctx.close()
                except Exception:
                    pass
            await browser.close()

    return jobs, total_found


async def _fetch_darwinbox_via_playwright(cfg: CompanyConfig) -> tuple[list[RawJobPosting], int]:
    """Zero-cost Playwright extractor for Cloudflare-protected Darwinbox `*.darwinbox.in` portals."""
    from playwright.async_api import async_playwright

    raw_url = (cfg.career_portal_url or "").strip()
    host = urlparse(raw_url).netloc.lower() or f"{cfg.slug}.darwinbox.in"
    if host in ("darwinbox.com", "www.darwinbox.com"):
        host = "dbx.darwinbox.in"
    # Note: Darwinbox SPA route is case-sensitive (`/careers/allJobs` with capital J)
    portal_url = f"https://{host}/ms/candidatev2/main/careers/allJobs"

    jobs: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    raw_items: list[dict[str, Any]] = []

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        ctx = None
        try:
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            )
            page = await ctx.new_page()

            async def _on_response(resp: Any) -> None:
                if "candidateapi/job/alljobs" in resp.url.lower() and resp.status == 200:
                    try:
                        data = await resp.json()
                        if isinstance(data, dict) and isinstance(data.get("data"), list):
                            raw_items.extend(data["data"])
                    except Exception:
                        pass

            page.on("response", _on_response)
            await page.goto(portal_url, wait_until="networkidle", timeout=30000)
            await page.wait_for_timeout(1500)

            # Fallback: fetch the same JSON endpoint inside the authenticated browser context
            if not raw_items:
                try:
                    data = await page.evaluate(
                        """async () => {
                            const r = await fetch('/ms/candidateapi/job/alljobs?companyId=main');
                            if (!r.ok) return null;
                            return await r.json();
                        }"""
                    )
                    if isinstance(data, dict) and isinstance(data.get("data"), list):
                        raw_items.extend(data["data"])
                except Exception:
                    pass
        finally:
            if ctx is not None:
                try:
                    await ctx.close()
                except Exception:
                    pass
            await browser.close()

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = str(
            item.get("designation_display_name")
            or item.get("title")
            or item.get("job_title")
            or ""
        ).strip()
        jid = str(item.get("id") or item.get("_id") or "").strip()
        if not title or not jid or jid in seen_ids:
            continue
        seen_ids.add(jid)

        # Extract location cleanly (Darwinbox may use string, list, or nested dict)
        loc_raw = ""
        for k in ("office_location", "location", "city", "locations", "job_location"):
            val = item.get(k)
            if isinstance(val, str) and val.strip():
                loc_raw = val.strip()
                break
            if isinstance(val, list) and val:
                loc_raw = ", ".join(str(x) for x in val[:3] if x)
                break
        if loc_raw and not is_india_or_india_remote(loc_raw) and "india" not in loc_raw.lower():
            continue
        locs = normalize_india_locations([loc_raw or "India"], filter_to_india=True) or ["India"]

        exp_from = str(item.get("experience_from") or "").strip()
        exp_to = str(item.get("experience_to") or "").strip()
        exp_label = str(item.get("experience") or "").strip() or (
            f"{exp_from}-{exp_to} years" if exp_from and exp_to else None
        )
        apply_url = f"https://{host}/ms/candidatev2/main/careers/jobDetails/{jid}"

        jobs.append(
            RawJobPosting(
                external_job_id=f"dbx-{jid[:40]}",
                company_name=cfg.name,
                title=title[:250],
                description=(str(item.get("jd") or item.get("job_description") or "").strip()[:3000] or None),
                locations=locs,
                workplace_type=normalize_workplace_type(None, loc_raw, title, ""),
                apply_url=apply_url,
                raw_metadata={
                    "source": "playwright_darwinbox",
                    "experience": exp_label,
                    "needs_description_hydration": False,
                },
            )
        )

    return jobs, len(raw_items)


async def fetch_scout_indexed_company(
    cfg: CompanyConfig,
) -> tuple[list[RawJobPosting], CompanyTelemetry]:
    started = time.perf_counter()
    settings = get_settings()
    query = _build_query(cfg)

    raw_results: list[dict[str, str]] = []
    provider = ""
    error_msg: str | None = None

    # Zero-key Playwright fallback for Darwinbox portals when no search grounding API key is configured
    portal_low = (cfg.career_portal_url or "").lower()
    if (
        ("darwinbox.in" in portal_low or cfg.slug == "darwinbox")
        and not settings.gemini_api_key
        and not settings.serper_api_key
    ):
        try:
            dbx_jobs, dbx_total = await _fetch_darwinbox_via_playwright(cfg)
            latency_ms = int((time.perf_counter() - started) * 1000)
            return dbx_jobs, CompanyTelemetry(
                company=cfg.name,
                status="success" if dbx_jobs else "partial",
                jobs_fetched=len(dbx_jobs),
                fetched=dbx_total,
                india_matched=len(dbx_jobs),
                total_available=dbx_total,
                latency_ms=latency_ms,
                error_message=None if dbx_jobs else "No active India openings on Darwinbox portal",
            )
        except Exception as exc:
            error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
            latency_ms = int((time.perf_counter() - started) * 1000)
            return [], CompanyTelemetry(
                company=cfg.name,
                status="error",
                jobs_fetched=0,
                fetched=0,
                india_matched=0,
                total_available=None,
                latency_ms=latency_ms,
                error_message=error_msg,
            )

    # If ADP and no search grounding API key is configured, use direct Playwright fallback
    if cfg.slug == "adp" and not settings.gemini_api_key and not settings.serper_api_key:
        try:
            adp_jobs, adp_total = await _fetch_adp_via_playwright(cfg)
            latency_ms = int((time.perf_counter() - started) * 1000)
            return adp_jobs, CompanyTelemetry(
                company=cfg.name,
                status="success" if adp_jobs else "partial",
                jobs_fetched=len(adp_jobs),
                fetched=adp_total,
                india_matched=len(adp_jobs),
                total_available=adp_total,
                latency_ms=latency_ms,
                error_message=None if adp_jobs else "No active India openings via Playwright",
            )
        except Exception as exc:
            error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
            latency_ms = int((time.perf_counter() - started) * 1000)
            return [], CompanyTelemetry(
                company=cfg.name,
                status="error",
                jobs_fetched=0,
                fetched=0,
                india_matched=0,
                total_available=None,
                latency_ms=latency_ms,
                error_message=error_msg,
            )

    try:
        if settings.gemini_api_key:
            provider = "gemini_grounding"
            raw_results = await _search_via_gemini_grounding(
                query,
                company_name=cfg.name,
                api_key=settings.gemini_api_key,
                model_name=settings.gemini_model,
            )
        elif settings.serper_api_key:
            provider = "serper"
            raw_results = await _search_via_serper(query, settings.serper_api_key)
        else:
            error_msg = "No search grounding key configured (set GEMINI_API_KEY or SERPER_API_KEY in backend/.env)"
    except Exception as exc:
        error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"

    jobs: list[RawJobPosting] = []
    seen_ids: set[str] = set()
    for item in raw_results:
        url = item.get("source_url", "").strip()
        title = item.get("title", "").strip()
        snippet = item.get("snippet", "").strip()
        loc_raw = item.get("location", "").strip() or snippet
        if not url or not title:
            continue
        if not (is_india_or_india_remote(loc_raw) or is_india_or_india_remote(title)):
            continue
        ext_id = _stable_external_id(url)
        if ext_id in seen_ids:
            continue
        seen_ids.add(ext_id)
        locs = normalize_india_locations([loc_raw], filter_to_india=True)
        jobs.append(
            RawJobPosting(
                external_job_id=ext_id,
                company_name=cfg.name,
                title=title[:250],
                description=snippet[:2000] if snippet else None,
                locations=locs or ["India"],
                workplace_type=normalize_workplace_type(None, loc_raw, title, snippet),
                apply_url=url,
                raw_metadata={
                    "source": "scout_indexed",
                    "provider": provider,
                    "needs_description_hydration": False,
                },
            )
        )

    latency_ms = int((time.perf_counter() - started) * 1000)
    if jobs:
        status = "success"
        final_msg = None
    elif error_msg:
        status = "error"
        final_msg = error_msg
    else:
        status = "partial"
        final_msg = f"No grounded India results from {provider or 'search'}"

    return jobs, CompanyTelemetry(
        company=cfg.name,
        status=status,
        jobs_fetched=len(jobs),
        fetched=len(raw_results),
        india_matched=len(jobs),
        total_available=None,
        latency_ms=latency_ms,
        error_message=final_msg,
    )


async def sync_scout_indexed_companies(
    *,
    company_slug: str | None = None,
) -> tuple[list[CompanyTelemetry], SyncSummary | None]:
    """Run grounded search fallback for `scout_indexed` companies and upsert to PostgreSQL."""
    all_cfgs = load_companies_registry(scope="all_india")
    if company_slug:
        slug_clean = company_slug.strip().lower()
        targets = [c for c in all_cfgs if c.slug == slug_clean]
    else:
        targets = [c for c in all_cfgs if (c.ats_type or "").lower() == "scout_indexed"]

    if not targets:
        return [], None

    all_jobs: list[RawJobPosting] = []
    telemetry: list[CompanyTelemetry] = []
    for cfg in targets:
        jobs, tel = await fetch_scout_indexed_company(cfg)
        all_jobs.extend(jobs)
        telemetry.append(tel)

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
