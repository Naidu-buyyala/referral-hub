"""Bulk-import Indian companies from CSV into `backend/app/fetchers/companies_registry.json`.

Usage:
    python -m app.scripts.import_companies_csv path/to/companies.csv

Expected CSV columns:
    name,slug,tier,ats_type,ats_board_token,careers_url,corporate_domains,active
    (corporate_domains can be semicolon- or pipe-separated, e.g. "acme.in;acme.com")
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from app.config.companies_registry import REGISTRY_JSON_PATH

VALID_ATS_TYPES = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "ai_scout"}


def import_companies_from_csv(csv_path: Path, registry_path: Path = REGISTRY_JSON_PATH) -> dict[str, int]:
    existing_items: list[dict] = json.loads(registry_path.read_text(encoding="utf-8"))
    by_slug: dict[str, dict] = {str(item["slug"]).strip().lower(): item for item in existing_items}

    added = 0
    updated = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            name = (row.get("name") or "").strip()
            slug = (row.get("slug") or "").strip().lower()
            if not name or not slug:
                continue

            ats_type = (row.get("ats_type") or "ai_scout").strip().lower()
            if ats_type not in VALID_ATS_TYPES:
                raise ValueError(f"Invalid ats_type '{ats_type}' for company '{name}'")

            token = (row.get("ats_board_token") or "").strip() or None
            tier = (row.get("tier") or "all_india").strip().lower()
            careers_url = (row.get("careers_url") or "").strip()
            raw_domains = (row.get("corporate_domains") or "").replace("|", ";").replace(",", ";")
            domains = [d.strip().lower() for d in raw_domains.split(";") if d.strip()]
            active_raw = (row.get("active") or "true").strip().lower()
            active = active_raw in {"1", "true", "yes", "y"}

            entry = {
                "slug": slug,
                "name": name,
                "tier": tier,
                "ats_type": ats_type,
                "ats_board_token": token,
                "careers_url": careers_url,
                "corporate_domains": domains,
                "active": active,
            }
            if slug in by_slug:
                merged = {**by_slug[slug], **entry}
                by_slug[slug] = merged
                updated += 1
            else:
                by_slug[slug] = entry
                added += 1

    ordered = list(by_slug.values())
    registry_path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")
    return {"added": added, "updated": updated, "total": len(ordered)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Import companies CSV into companies_registry.json")
    parser.add_argument("csv_file", type=Path, help="Path to CSV file")
    args = parser.parse_args()
    stats = import_companies_from_csv(args.csv_file)
    print("Companies registry import complete:", stats)


if __name__ == "__main__":
    main()
