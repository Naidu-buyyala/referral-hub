"""Standalone CLI entrypoint for the daily Playwright Workday fallback worker.

Usage (cron every 12-24h):
    python -m app.scripts.sync_playwright_workday
    python -m app.scripts.sync_playwright_workday --company target
"""
from __future__ import annotations

import argparse
import asyncio
import logging

from app.services.playwright_workday_sync import sync_playwright_workday_companies


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Sync WAF-blocked Workday tenants via headless Playwright.")
    parser.add_argument("--company", type=str, default=None, help="Optional single company slug (e.g., target)")
    parser.add_argument("--limit", type=int, default=200, help="Max jobs per company (0 = unlimited)")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    telemetry, summary = await sync_playwright_workday_companies(
        company_slug=args.company,
        limit_per_company=args.limit,
    )
    for t in telemetry:
        print(f"{t.status:7s} | india={t.india_matched:3d} | total={t.fetched:3d} | {t.latency_ms:6d}ms | {t.company} | {t.error_message or ''}")
    if summary:
        print(f"Summary: total_active={summary.total_active}, inserted={summary.inserted}, updated={summary.updated}")


if __name__ == "__main__":
    asyncio.run(_main())
