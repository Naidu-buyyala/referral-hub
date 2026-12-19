"""Modular autonomous scout base agent with Grounded Search & 3-tier adaptive crawling."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import now_ist
from app.db.models import ScoutDiscoveredSource
from app.fetchers.utils import DEFAULT_HEADERS, strip_html

logger = logging.getLogger(__name__)
settings = get_settings()

ScoutMode = Literal["walkins", "company_jobs"]

_BOT_CHALLENGE_RE = re.compile(
    r"(?:cf-turnstile|challenge-platform|verify\s+you\s+are\s+human|g-recaptcha|h-captcha|access\s+denied.*cloudflare|attention\s+required!\s*\|\s*cloudflare)",
    re.IGNORECASE,
)


def is_playwright_available() -> bool:
    """Return True if playwright or patchright async API is installed in the Python environment."""
    return bool(
        importlib.util.find_spec("playwright") or importlib.util.find_spec("patchright")
    )


def extract_domain(url: str | None) -> str:
    if not url:
        return ""
    host = urlparse(url.strip()).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host[:255]


class GroundedSource(BaseModel):
    title: str = ""
    uri: str = ""


class GroundedSearchResult(BaseModel):
    query: str
    region: str = ""
    summary_text: str = ""
    sources: list[GroundedSource] = Field(default_factory=list)
    error: str | None = None


class AdaptiveFetchResult(BaseModel):
    url: str
    domain: str
    tier_used: str  # "tier1_httpx" | "tier2_playwright" | "tier3_grounded_fallback"
    status: str  # "active" | "js_rendered" | "blocked" | "error"
    http_status: int | None = None
    html: str = ""
    clean_text: str = ""
    next_data_json: dict[str, Any] | None = None
    error: str | None = None


class BaseAutonomousScoutAgent(ABC):
    """Reusable autonomous web-discovering & 3-tier adaptive-crawling agent."""

    agent_name: str = "base_autonomous_scout"
    mode: ScoutMode = "walkins"

    def __init__(self, *, mode: ScoutMode = "walkins") -> None:
        self.mode = mode
        self._lock = asyncio.Lock()
        self._status: dict[str, Any] = {
            "agent_name": self.agent_name,
            "mode": self.mode,
            "status": "idle",
            "city_scope": "all_india",
            "gemini_configured": bool(settings.gemini_api_key),
            "playwright_available": is_playwright_available(),
            "queries_run": 0,
            "queries_total": 0,
            "pages_paginated": 0,
            "full_descriptions_read": 0,
            "multi_role_drives_expanded": 0,
            "discovered_websites": [],
            "auto_published_count": 0,
            "pending_review_count": 0,
            "rejected_expired_count": 0,
            "rejected_invalid_count": 0,
            "started_at": None,
            "finished_at": None,
            "elapsed_seconds": 0.0,
            "logs": [],
            "last_error": None,
        }

    def get_status(self) -> dict[str, Any]:
        snapshot = dict(self._status)
        snapshot["gemini_configured"] = bool(get_settings().gemini_api_key)
        snapshot["playwright_available"] = is_playwright_available()
        snapshot["logs"] = list(self._status.get("logs") or [])
        snapshot["discovered_websites"] = [
            dict(item) for item in (self._status.get("discovered_websites") or [])
        ]
        if snapshot.get("status") == "running" and snapshot.get("_started_mono"):
            snapshot["elapsed_seconds"] = round(
                max(0.0, time.monotonic() - float(snapshot["_started_mono"])), 1
            )
        snapshot.pop("_started_mono", None)
        return snapshot

    def append_log(self, message: str) -> None:
        ts = now_ist().strftime("%H:%M:%S IST")
        logs: list[str] = list(self._status.get("logs") or [])
        logs.append(f"[{ts}] {message}")
        self._status["logs"] = logs[-100:]

    def upsert_discovered_website_telemetry(
        self,
        *,
        domain: str,
        sample_url: str,
        source_type: str = "grounded_discovery",
        tier_used: str = "tier1_httpx",
        status: str = "active",
        drives_found_delta: int = 0,
    ) -> None:
        if not domain:
            return
        items: list[dict[str, Any]] = list(self._status.get("discovered_websites") or [])
        for entry in items:
            if entry.get("domain") == domain:
                if sample_url:
                    entry["sample_url"] = sample_url
                if source_type:
                    entry["source_type"] = source_type
                entry["tier_used"] = tier_used
                entry["status"] = status
                entry["drives_found"] = int(entry.get("drives_found") or 0) + drives_found_delta
                self._status["discovered_websites"] = items
                return
        items.append(
            {
                "domain": domain,
                "sample_url": sample_url,
                "source_type": source_type,
                "tier_used": tier_used,
                "status": status,
                "drives_found": drives_found_delta,
            }
        )
        self._status["discovered_websites"] = items

    def mark_queued(self, city_scope: str = "all_india") -> dict[str, Any]:
        self._status.update(
            {
                "agent_name": self.agent_name,
                "mode": self.mode,
                "status": "running",
                "city_scope": city_scope,
                "gemini_configured": bool(get_settings().gemini_api_key),
                "playwright_available": is_playwright_available(),
                "queries_run": 0,
                "queries_total": 0,
                "pages_paginated": 0,
                "full_descriptions_read": 0,
                "multi_role_drives_expanded": 0,
                "discovered_websites": [],
                "auto_published_count": 0,
                "pending_review_count": 0,
                "rejected_expired_count": 0,
                "rejected_invalid_count": 0,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "finished_at": None,
                "elapsed_seconds": 0.0,
                "logs": [],
                "last_error": None,
                "_started_mono": time.monotonic(),
            }
        )
        self.append_log(f"Queued {self.agent_name} (mode={self.mode}, scope={city_scope}).")
        return self.get_status()

    async def grounded_search(
        self,
        query: str,
        *,
        region: str = "",
        system_instruction: str = "",
    ) -> GroundedSearchResult:
        """Execute a Gemini call with Google Search Grounding (`google_search` tool)."""
        cur_settings = get_settings()
        if not cur_settings.gemini_api_key:
            return GroundedSearchResult(
                query=query,
                region=region,
                error="GEMINI_API_KEY is missing in backend/.env.",
            )
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            return GroundedSearchResult(
                query=query,
                region=region,
                error=f"google-genai package not available: {exc}",
            )

        def _invoke() -> GroundedSearchResult:
            client = genai.Client(api_key=cur_settings.gemini_api_key)
            cfg = types.GenerateContentConfig(
                tools=[{"google_search": {}}],
                system_instruction=system_instruction or None,
                temperature=0.1,
            )
            resp = client.models.generate_content(
                model=cur_settings.gemini_model,
                contents=query,
                config=cfg,
            )
            sources: list[GroundedSource] = []
            seen_uris: set[str] = set()
            candidates = getattr(resp, "candidates", None) or []
            if candidates:
                gmeta = getattr(candidates[0], "grounding_metadata", None)
                chunks = getattr(gmeta, "grounding_chunks", None) or []
                for ch in chunks:
                    web = getattr(ch, "web", None)
                    if web is None:
                        continue
                    uri = str(getattr(web, "uri", "") or "").strip()
                    title = str(getattr(web, "title", "") or "").strip()
                    if uri and uri not in seen_uris:
                        seen_uris.add(uri)
                        sources.append(GroundedSource(title=title, uri=uri))
            return GroundedSearchResult(
                query=query,
                region=region,
                summary_text=str(getattr(resp, "text", "") or "").strip(),
                sources=sources,
            )

        try:
            return await asyncio.to_thread(_invoke)
        except Exception as exc:
            logger.warning("Gemini grounded search failed for '%s': %s", query, exc)
            return GroundedSearchResult(
                query=query,
                region=region,
                error=str(exc)[:300],
            )

    @staticmethod
    def _parse_next_data(html: str) -> dict[str, Any] | None:
        soup = BeautifulSoup(html, "html.parser")
        tag = soup.select_one("script#__NEXT_DATA__")
        if not tag:
            return None
        try:
            parsed = json.loads(tag.get_text(strip=True))
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    async def _tier2_playwright_fetch(self, url: str) -> tuple[str | None, str | None]:
        """Tier 2 JS-rendering escalation using Playwright/Patchright Chromium (never bypasses CAPTCHAs)."""
        if not is_playwright_available():
            return None, "Playwright not installed (install playwright + chromium for JS rendering)."

        async def _render() -> tuple[str | None, str | None]:
            async_playwright = None
            try:
                from patchright.async_api import async_playwright as pw_async  # type: ignore

                async_playwright = pw_async
            except ImportError:
                try:
                    from playwright.async_api import async_playwright as pw_async  # type: ignore

                    async_playwright = pw_async
                except ImportError:
                    return None, "Playwright async API unavailable."

            try:
                async with async_playwright() as pw:
                    browser = await pw.chromium.launch(headless=True)
                    try:
                        context = await browser.new_context(
                            user_agent=DEFAULT_HEADERS["User-Agent"],
                            viewport={"width": 1280, "height": 800},
                        )
                        page = await context.new_page()
                        await page.goto(url, wait_until="networkidle", timeout=22000)
                        html = await page.content()
                        return html, None
                    finally:
                        await browser.close()
            except Exception as exc:
                msg = str(exc)
                if "Executable doesn't exist" in msg or "playwright install" in msg.lower():
                    return None, "Chromium browser binary missing (run: playwright install chromium)."
                return None, msg[:200]

        return await _render()

    async def adaptive_fetch_url(
        self,
        client: httpx.AsyncClient,
        url: str,
        *,
        allow_browser_escalation: bool = True,
    ) -> AdaptiveFetchResult:
        """3-tier adaptive fetcher: Tier 1 httpx -> Tier 2 Playwright JS -> Tier 3 Grounded fallback."""
        domain = extract_domain(url)
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
        }

        # Tier 1: Direct async httpx
        try:
            resp = await client.get(url, headers=headers, timeout=httpx.Timeout(12.0, connect=5.0))
            html = resp.text or ""
            clean_text = strip_html(html)
            next_data = self._parse_next_data(html)
            has_challenge = bool(_BOT_CHALLENGE_RE.search(html))

            if resp.status_code == 200 and not has_challenge and (len(clean_text) >= 400 or next_data is not None):
                return AdaptiveFetchResult(
                    url=url,
                    domain=domain,
                    tier_used="tier1_httpx",
                    status="active",
                    http_status=resp.status_code,
                    html=html,
                    clean_text=clean_text,
                    next_data_json=next_data,
                )

            if has_challenge:
                return AdaptiveFetchResult(
                    url=url,
                    domain=domain,
                    tier_used="tier3_grounded_fallback",
                    status="blocked",
                    http_status=resp.status_code,
                    error="Anti-bot / CAPTCHA challenge detected; escalating to Tier 3 Grounded fallback.",
                )

            needs_js = resp.status_code in (202, 403) or len(clean_text) < 400
            if needs_js and allow_browser_escalation:
                rendered_html, pw_err = await self._tier2_playwright_fetch(url)
                if rendered_html:
                    if _BOT_CHALLENGE_RE.search(rendered_html):
                        return AdaptiveFetchResult(
                            url=url,
                            domain=domain,
                            tier_used="tier3_grounded_fallback",
                            status="blocked",
                            http_status=resp.status_code,
                            error="CAPTCHA / challenge present after JS render; escalating to Tier 3.",
                        )
                    rendered_clean = strip_html(rendered_html)
                    return AdaptiveFetchResult(
                        url=url,
                        domain=domain,
                        tier_used="tier2_playwright",
                        status="js_rendered",
                        http_status=200,
                        html=rendered_html,
                        clean_text=rendered_clean,
                        next_data_json=self._parse_next_data(rendered_html),
                    )
                if pw_err:
                    logger.debug("Tier 2 Playwright skipped for %s: %s", domain, pw_err)
                    return AdaptiveFetchResult(
                        url=url,
                        domain=domain,
                        tier_used="tier3_grounded_fallback",
                        status="blocked" if resp.status_code in (403, 429) else "error",
                        http_status=resp.status_code,
                        error=pw_err,
                    )

            return AdaptiveFetchResult(
                url=url,
                domain=domain,
                tier_used="tier3_grounded_fallback",
                status="blocked" if resp.status_code in (403, 429) else "error",
                http_status=resp.status_code,
                html=html,
                clean_text=clean_text,
                error=f"HTTP {resp.status_code} (thin or blocked response)",
            )
        except Exception as exc:
            return AdaptiveFetchResult(
                url=url,
                domain=domain,
                tier_used="tier3_grounded_fallback",
                status="error",
                error=str(exc)[:180],
            )

    @staticmethod
    async def persist_discovered_source(
        session: AsyncSession,
        *,
        domain: str,
        sample_url: str,
        source_type: str = "grounded_discovery",
        status: str = "active",
        drives_found_delta: int = 0,
    ) -> ScoutDiscoveredSource | None:
        if not domain:
            return None
        now = datetime.now(timezone.utc)
        existing = (
            await session.execute(
                select(ScoutDiscoveredSource).where(ScoutDiscoveredSource.domain == domain)
            )
        ).scalar_one_or_none()
        if existing is not None:
            if sample_url:
                existing.sample_url = sample_url
            if source_type:
                existing.source_type = source_type
            existing.status = status[:32]
            existing.last_crawled_at = now
            existing.drives_found_count = int(existing.drives_found_count or 0) + max(0, drives_found_delta)
            return existing

        row = ScoutDiscoveredSource(
            domain=domain[:255],
            sample_url=sample_url[:1000] if sample_url else f"https://{domain}",
            source_type=source_type[:40],
            last_crawled_at=now,
            drives_found_count=max(0, drives_found_delta),
            status=status[:32],
        )
        session.add(row)
        return row

    @abstractmethod
    def build_queries(self, *, city: str | None = None) -> list[tuple[str, str]]:
        """Build targeted `(region_label, query_string)` pairs for grounded discovery."""

    @abstractmethod
    async def extract_and_validate(
        self,
        findings: list[GroundedSearchResult],
    ) -> list[Any]:
        """Extract structured records and enforce zero-fabrication rules."""

    @abstractmethod
    async def run(self, *, city: str | None = None) -> dict[str, Any]:
        """Execute autonomous discovery, adaptive crawling, validation, and persistence."""


BaseScoutAgent = BaseAutonomousScoutAgent
