"""Shared ingestion diagnostics classification & polite per-host rate limiting."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from app.config.companies_registry import CompanyConfig

DEFAULT_RATE_LIMIT_COOLDOWN = timedelta(seconds=120)

_HOST_SEMAPHORES: dict[str, asyncio.Semaphore] = {}
_HOST_COOLDOWN_UNTIL: dict[str, datetime] = {}


def extract_host(url_or_host: str) -> str:
    raw = (url_or_host or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        return (urlparse(raw).netloc or "").split(":")[0].lower()
    return raw.split("/")[0].split(":")[0].lower()


def is_host_cooling_down(url_or_host: str, *, now: datetime | None = None) -> tuple[bool, int]:
    """Return `(cooling_down, remaining_seconds)` if a host recently returned HTTP 429."""
    host = extract_host(url_or_host)
    if not host:
        return False, 0
    until = _HOST_COOLDOWN_UNTIL.get(host)
    if until is None:
        return False, 0
    ref = now or datetime.now(timezone.utc)
    if ref >= until:
        _HOST_COOLDOWN_UNTIL.pop(host, None)
        return False, 0
    return True, max(1, int((until - ref).total_seconds()))


def mark_host_rate_limited(
    url_or_host: str,
    *,
    cooldown: timedelta = DEFAULT_RATE_LIMIT_COOLDOWN,
    retry_after_header: str | None = None,
) -> None:
    """Record a polite cooldown window for a host that returned HTTP 429."""
    host = extract_host(url_or_host)
    if not host:
        return
    seconds = cooldown.total_seconds()
    if retry_after_header:
        try:
            seconds = max(seconds, min(float(retry_after_header.strip()), 600.0))
        except ValueError:
            pass
    _HOST_COOLDOWN_UNTIL[host] = datetime.now(timezone.utc) + timedelta(seconds=seconds)


@asynccontextmanager
async def host_throttle(url_or_host: str, max_concurrent: int = 1) -> AsyncIterator[None]:
    """Serialize requests to rate-limited hosts (e.g. Workday CXS, Zwayam)."""
    host = extract_host(url_or_host)
    if not host:
        yield
        return
    sem = _HOST_SEMAPHORES.get(host)
    if sem is None:
        sem = asyncio.Semaphore(max(1, max_concurrent))
        _HOST_SEMAPHORES[host] = sem
    async with sem:
        yield


def classify_diagnostic_code(exc_or_msg: BaseException | str | None) -> str:
    """Map an exception or sync message to a canonical diagnostic code."""
    if exc_or_msg is None:
        return "other_error"
    if isinstance(exc_or_msg, httpx.HTTPStatusError):
        code = exc_or_msg.response.status_code
        if code == 403:
            return "blocked_by_portal_403"
        if code == 429:
            return "rate_limited_429"
        if code in (404, 410):
            return "dead_url_404_410"
        if code == 504:
            return "timeout_504"
        return f"http_{code}"
    if isinstance(exc_or_msg, (httpx.TimeoutException, asyncio.TimeoutError)):
        return "timeout_504"

    msg = str(exc_or_msg).lower()
    if "429" in msg or "rate limit" in msg or "cooling down" in msg:
        return "rate_limited_429"
    if "403" in msg or "blocked by portal" in msg or "cloudflare" in msg or "access denied" in msg:
        return "blocked_by_portal_403"
    if "404" in msg or "410" in msg:
        return "dead_url_404_410"
    if any(k in msg for k in ("ssl", "certificate", "getaddrinfo", "connecterror", "name or service")):
        return "tls_dns_error"
    if "timeout" in msg or "timed out" in msg or "504" in msg:
        return "timeout_504"
    if "missing ats_slug" in msg or "no automated ats" in msg or "manual company" in msg:
        return "needs_ats_mapping"
    if "0 matched india" in msg:
        return "no_india_roles"
    if "0 kept after date filter" in msg:
        return "stale_only"
    return "other_error"


def resolve_canonical_ats(cfg: CompanyConfig) -> tuple[str, str | None]:
    """Single source of truth mapping a `CompanyConfig` to Postgres `(ats_type, ats_slug)`."""
    ats_type = (cfg.ats_type or "ai_scout").strip().lower()
    if ats_type in {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "zwayam", "zohorecruit", "recruitee", "rippling", "bamboohr", "successfactors", "manatal", "gem", "recruiterbox", "pinpoint", "teamtailor", "personio", "atlassian", "keka", "urbancompany", "playwright_workday", "scout_indexed"}:
        return ats_type, (cfg.ats_board_token or None)
    if cfg.slug == "amazon" or cfg.stage_a_config.get("custom_key") == "amazon":
        return "amazon", "amazon"
    if ats_type == "workday" or cfg.stage_a_provider == "workday":
        tenant = str(cfg.stage_a_config.get("tenant") or "").strip()
        site = str(cfg.stage_a_config.get("site") or "").strip()
        if tenant and site:
            return "workday", f"{tenant}/{site}"
        return "workday", (cfg.ats_board_token or None)
    return ats_type, (cfg.ats_board_token or None)
