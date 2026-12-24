"""Bulk-import companies from CSV into `companies_registry.json` AND optionally PostgreSQL + live ATS sync.

Usage:
    # 1. Registry JSON only:
    python -m app.scripts.import_companies_csv path/to/companies.csv

    # 2. Registry JSON + upsert into PostgreSQL:
    python -m app.scripts.import_companies_csv path/to/companies.csv --db

    # 3. Registry JSON + PostgreSQL upsert + trigger bulk ATS sync:
    python -m app.scripts.import_companies_csv path/to/companies.csv --db --sync

Expected CSV columns (flexible aliases supported):
    name (or company_name), slug (auto-generated if blank), tier (tier_1|tier_2|tier_3|standard|all_india),
    ats_type, ats_board_token (or ats_slug), careers_url, corporate_domains (or domain), active
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
from pathlib import Path

from sqlalchemy import select

from app.config.companies_registry import REGISTRY_JSON_PATH
from app.db.models import Company
from app.db.session import AsyncSessionLocal
from app.services.ats_sync_service import run_bulk_ats_sync
from app.services.pro_service import tier_pricing

VALID_ATS_TYPES = {
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workable",
    "zohorecruit",
    "bamboohr",
    "rippling",
    "recruiterbox",
    "successfactors",
    "manatal",
    "pinpoint",
    "teamtailor",
    "recruitee",
    "gem",
    "personio",
    "workday",
    "playwright_workday",
    "scout_indexed",
    "keka",
    "amazon",
    "urbancompany",
    "atlassian",
    "zwayam",
    "ai_scout",
    "manual",
}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return s[:120] or "company"


def _normalize_tier(raw: str | None) -> str:
    t = (raw or "standard").strip().lower()
    if t in ("tier_1", "tier1", "t1"):
        return "tier_1"
    if t in ("tier_2", "tier2", "t2"):
        return "tier_2"
    if t in ("tier_3", "tier3", "t3"):
        return "tier_3"
    return "standard"


def parse_companies_csv(csv_path: Path) -> tuple[list[dict], list[str]]:
    entries: list[dict] = []
    warnings: list[str] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for line_no, row in enumerate(reader, start=2):
            name = (row.get("name") or row.get("company_name") or "").strip()
            if not name:
                continue
            slug = (row.get("slug") or "").strip().lower() or _slugify(name)
            ats_type = (row.get("ats_type") or "ai_scout").strip().lower()
            if ats_type not in VALID_ATS_TYPES:
                warnings.append(f"Line {line_no}: unknown ats_type '{ats_type}' for '{name}' -> defaulting to 'ai_scout'")
                ats_type = "ai_scout"

            token = (row.get("ats_board_token") or row.get("ats_slug") or "").strip() or None
            tier = _normalize_tier(row.get("tier"))
            careers_url = (row.get("careers_url") or row.get("url") or "").strip()
            raw_domains = (
                (row.get("corporate_domains") or row.get("domain") or "")
                .replace("|", ";")
                .replace(",", ";")
            )
            domains = [d.strip().lower() for d in raw_domains.split(";") if d.strip()]
            active_raw = (row.get("active") or "true").strip().lower()
            active = active_raw in {"1", "true", "yes", "y", ""}

            entries.append(
                {
                    "slug": slug,
                    "name": name,
                    "tier": tier,
                    "ats_type": ats_type,
                    "ats_board_token": token,
                    "careers_url": careers_url,
                    "corporate_domains": domains,
                    "active": active,
                }
            )
    return entries, warnings


def import_companies_to_registry(
    entries: list[dict],
    registry_path: Path = REGISTRY_JSON_PATH,
) -> dict[str, int]:
    existing_items: list[dict] = json.loads(registry_path.read_text(encoding="utf-8"))
    by_slug: dict[str, dict] = {str(item["slug"]).strip().lower(): item for item in existing_items}

    added = 0
    updated = 0
    for entry in entries:
        slug = entry["slug"]
        if slug in by_slug:
            by_slug[slug] = {**by_slug[slug], **entry}
            updated += 1
        else:
            by_slug[slug] = entry
            added += 1

    ordered = list(by_slug.values())
    registry_path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")
    return {"added": added, "updated": updated, "total": len(ordered)}


async def upsert_companies_to_db(entries: list[dict]) -> dict[str, int]:
    added = 0
    updated = 0
    async with AsyncSessionLocal() as db:
        existing_rows = (await db.execute(select(Company))).scalars().all()
        by_slug = {c.slug.strip().lower(): c for c in existing_rows}

        for entry in entries:
            slug = entry["slug"]
            fee_inr, _ = tier_pricing(entry["tier"])
            if slug in by_slug:
                c = by_slug[slug]
                c.name = entry["name"]
                c.tier = entry["tier"]
                c.referral_fee_inr = fee_inr
                if entry["ats_type"]:
                    c.ats_type = entry["ats_type"]
                if entry["ats_board_token"]:
                    c.ats_slug = entry["ats_board_token"]
                if entry["careers_url"]:
                    c.career_portal_url = entry["careers_url"]
                c.is_active = entry["active"]
                updated += 1
            else:
                c = Company(
                    slug=slug,
                    name=entry["name"],
                    tier=entry["tier"],
                    referral_fee_inr=fee_inr,
                    ats_type=entry["ats_type"],
                    ats_slug=entry["ats_board_token"],
                    career_portal_url=entry["careers_url"] or f"https://www.{slug}.com/careers",
                    is_active=entry["active"],
                )
                db.add(c)
                by_slug[slug] = c
                added += 1

        await db.commit()
    return {"db_added": added, "db_updated": updated}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import companies CSV into registry JSON, PostgreSQL, and optionally sync live jobs.")
    parser.add_argument("csv_file", type=Path, help="Path to CSV file")
    parser.add_argument("--db", action="store_true", help="Upsert imported companies into PostgreSQL")
    parser.add_argument("--sync", action="store_true", help="Run bulk ATS sync after DB upsert (implies --db)")
    parser.add_argument("--sync-limit", type=int, default=3000, help="Max companies to sync when --sync is passed")
    args = parser.parse_args()

    entries, warnings = parse_companies_csv(args.csv_file)
    for w in warnings[:20]:
        print("WARN:", w)
    if len(warnings) > 20:
        print(f"WARN: ... and {len(warnings) - 20} more warnings")

    reg_stats = import_companies_to_registry(entries)
    print("Registry JSON import complete:", reg_stats)

    if args.db or args.sync:
        db_stats = asyncio.run(upsert_companies_to_db(entries))
        print("PostgreSQL upsert complete:", db_stats)

    if args.sync:
        print(f"Starting bulk ATS sync (limit={args.sync_limit})...")
        sync_stats = asyncio.run(run_bulk_ats_sync(limit=args.sync_limit))
        print("Bulk ATS sync complete:", sync_stats)


if __name__ == "__main__":
    main()
