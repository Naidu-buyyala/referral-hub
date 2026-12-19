"""Sync canonical registry company names and prune orphaned non-company DB rows."""
from __future__ import annotations

import asyncio

from sqlalchemy import func, select

from app.config.companies_registry import load_companies_registry
from app.db.models import (
    Company,
    CompanyInsight,
    CompanyWaitlist,
    Job,
    ReferralRequest,
    ReferrerInvite,
    ReferrerVerification,
)
from app.db.session import AsyncSessionLocal, engine
from app.services.job_ingestion_service import sync_registry_to_db

_CANONICAL_RENAMES: dict[str, str] = {
    "capco": "Capco",
    "global-consulting-gc": "Global Consulting GC",
    "infraen-india-private-limited": "Infraen (India) Private Limited",
}


async def cleanup_companies() -> dict[str, int]:
    reg_slugs = {
        c.slug.lower()
        for c in load_companies_registry(scope="all_india", include_inactive=True)
    }

    async with AsyncSessionLocal() as db:
        synced_count = await sync_registry_to_db(db)

        rows = (await db.execute(select(Company))).scalars().all()
        by_name = {c.name.lower(): c for c in rows}
        renamed = 0
        deleted_orphans = 0

        for comp in rows:
            target_name = _CANONICAL_RENAMES.get(comp.slug.lower())
            if target_name and comp.name != target_name:
                owner = by_name.get(target_name.lower())
                if owner is None or owner.id == comp.id:
                    by_name.pop(comp.name.lower(), None)
                    comp.name = target_name
                    by_name[target_name.lower()] = comp
                    renamed += 1

            if comp.slug.lower() in reg_slugs:
                continue

            has_job = (
                await db.execute(select(func.count(Job.id)).where(Job.company_id == comp.id))
            ).scalar_one()
            has_ref = (
                await db.execute(
                    select(func.count(ReferrerVerification.id)).where(
                        ReferrerVerification.company_id == comp.id
                    )
                )
            ).scalar_one()
            has_req = (
                await db.execute(
                    select(func.count(ReferralRequest.id)).where(
                        ReferralRequest.company_id == comp.id
                    )
                )
            ).scalar_one()
            has_wait = (
                await db.execute(
                    select(func.count(CompanyWaitlist.id)).where(
                        CompanyWaitlist.company_id == comp.id
                    )
                )
            ).scalar_one()
            has_inv = (
                await db.execute(
                    select(func.count(ReferrerInvite.id)).where(
                        ReferrerInvite.company_id == comp.id
                    )
                )
            ).scalar_one()
            has_ins = (
                await db.execute(
                    select(func.count(CompanyInsight.id)).where(
                        CompanyInsight.company_id == comp.id
                    )
                )
            ).scalar_one()

            if (has_job + has_ref + has_req + has_wait + has_inv + has_ins) == 0:
                await db.delete(comp)
                deleted_orphans += 1

        await db.commit()

    await engine.dispose()
    return {
        "registry_synced": synced_count,
        "renamed": renamed,
        "deleted_orphans": deleted_orphans,
    }


if __name__ == "__main__":
    stats = asyncio.run(cleanup_companies())
    print("Company cleanup complete:", stats)
