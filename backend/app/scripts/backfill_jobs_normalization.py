"""Backfill central experience parsing, seniority levels, skills, and 60-day freshness across all jobs.

Usage:
    python -m app.scripts.backfill_jobs_normalization
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.db.models import Company, Job
from app.db.session import AsyncSessionLocal
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.utils import classify_normalized_role, extract_skills
from app.services.job_ingestion_service import is_stale_posting


async def run_backfill() -> dict[str, int]:
    now = datetime.now(timezone.utc)
    processed = 0
    exp_updated = 0
    seniority_updated = 0
    stale_deactivated = 0

    async with AsyncSessionLocal() as session:
        jobs = (await session.execute(select(Job))).scalars().all()
        for job in jobs:
            processed += 1
            parsed = extract_experience_range(
                title=job.title,
                description=job.description,
                raw_metadata=None,
            )

            if (
                job.experience_min_years != parsed.min_experience_years
                or job.experience_max_years != parsed.max_experience_years
                or job.experience_label != parsed.experience_label
            ):
                job.experience_min_years = parsed.min_experience_years
                job.experience_max_years = parsed.max_experience_years
                job.experience_label = parsed.experience_label
                exp_updated += 1

            if job.seniority_level != parsed.seniority_level:
                job.seniority_level = parsed.seniority_level
                seniority_updated += 1

            re_extracted = extract_skills(job.title, job.description)
            merged_skills = list(
                dict.fromkeys([s for s in [*re_extracted, *(job.skills or [])] if s])
            )[:10]
            if merged_skills != (job.skills or []):
                job.skills = merged_skills

            norm_role = classify_normalized_role(job.title, merged_skills)
            if job.normalized_role != norm_role:
                job.normalized_role = norm_role

            if job.is_active and is_stale_posting(job.posted_at, now):
                job.is_active = False
                stale_deactivated += 1

        await session.flush()

        # Recompute active_jobs_count for all companies
        companies = (await session.execute(select(Company))).scalars().all()
        for company in companies:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(Job.id)).where(
                            Job.company_id == company.id,
                            Job.is_active.is_(True),
                        )
                    )
                ).scalar_one()
                or 0
            )
            company.active_jobs_count = cnt

        active_total = int(
            (
                await session.execute(
                    select(func.count(Job.id)).where(Job.is_active.is_(True))
                )
            ).scalar_one()
            or 0
        )

        await session.commit()

    return {
        "total_processed": processed,
        "experience_updated": exp_updated,
        "seniority_updated": seniority_updated,
        "stale_deactivated": stale_deactivated,
        "active_remaining": active_total,
    }


def main() -> None:
    stats = asyncio.run(run_backfill())
    print("Backfill complete:", stats)


if __name__ == "__main__":
    main()
