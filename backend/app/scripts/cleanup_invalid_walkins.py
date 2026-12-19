"""Cleanup script purging or deactivating invalid walk-in rows in PostgreSQL."""
from __future__ import annotations

import asyncio

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import selectinload

from app.db.models import Company, Job, ReferralRequest
from app.db.session import AsyncSessionLocal
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.walkin_parser import extract_walkin_details
from app.fetchers.walkin_scout import (
    FALLBACK_PHYSICAL_VENUE,
    _extract_poc_line,
    _infer_venue,
    is_valid_walkin_company,
    is_valid_walkin_drive,
    resolve_relative_walkin_date,
)


async def cleanup_invalid_walkins() -> dict[str, int]:
    """Re-parse and delete/deactivate expired, placeholder, truncated, or city-mismatched walk-ins."""
    scanned = 0
    deleted = 0
    deactivated = 0
    updated_fields = 0
    kept_valid = 0
    deleted_companies = 0

    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(Job)
                .options(selectinload(Job.company))
                .where(Job.is_walkin.is_(True))
            )
        ).scalars().all()
        scanned = len(rows)

        delete_ids = []
        for job in rows:
            combined = f"{job.title}\n{job.description or ''}"
            company_name = job.company.name if job.company else ""
            det = extract_walkin_details(
                title=job.title,
                description=job.description,
                explicit_is_walkin=True,
            )
            resolved_date, explicitly_expired = resolve_relative_walkin_date(
                combined,
                explicit_date=det.walkin_date,
                allow_default_fallback=False,
                post_published_at=job.posted_at or job.first_seen_at,
                strict_explicit_date=True,
            )

            # Never keep rows with an explicit past date, or crawled rows lacking an explicit upcoming date.
            if explicitly_expired:
                effective_date = None
            elif resolved_date is not None:
                effective_date = resolved_date
            elif job.source_type in ("admin_manual", "candidate_submitted") and job.walkin_venue != FALLBACK_PHYSICAL_VENUE:
                effective_date = job.walkin_date
            else:
                effective_date = None

            extracted_venue = det.walkin_venue or _infer_venue(
                combined, None, allow_office_fallback=False
            )
            effective_venue = extracted_venue or job.walkin_venue
            effective_slot = det.walkin_time_slot or job.walkin_time_slot
            effective_poc = det.walkin_poc_details or _extract_poc_line(combined) or job.walkin_poc_details

            is_valid, _reasons = is_valid_walkin_drive(
                title=job.title,
                raw_text=job.description,
                walkin_venue=effective_venue,
                walkin_city=job.walkin_city,
                walkin_date=effective_date,
                company_name=company_name,
            )
            if is_valid and job.is_active:
                changed = False
                if effective_date and job.walkin_date != effective_date:
                    job.walkin_date = effective_date
                    changed = True
                if effective_venue and job.walkin_venue != effective_venue:
                    job.walkin_venue = effective_venue[:1000]
                    changed = True
                if effective_slot and job.walkin_time_slot != effective_slot:
                    job.walkin_time_slot = effective_slot[:120]
                    changed = True
                if effective_poc and job.walkin_poc_details != effective_poc:
                    job.walkin_poc_details = effective_poc[:255]
                    changed = True
                exp = extract_experience_range(title=job.title, description=job.description)
                if exp.min_experience_years is not None and (
                    job.experience_min_years != exp.min_experience_years
                    or job.experience_max_years is not None
                ):
                    job.experience_min_years = exp.min_experience_years
                    job.experience_max_years = None
                    job.experience_label = f"{exp.min_experience_years}+ yrs"
                    changed = True
                if changed:
                    updated_fields += 1
                kept_valid += 1
                continue

            has_referral = bool(
                (
                    await session.execute(
                        select(exists().where(ReferralRequest.job_id == job.id))
                    )
                ).scalar()
            )
            if not has_referral and job.external_job_id.startswith("walkin-"):
                delete_ids.append(job.id)
                deleted += 1
            else:
                job.is_walkin = False
                job.is_active = False
                deactivated += 1

        if delete_ids:
            await session.execute(delete(Job).where(Job.id.in_(delete_ids)))
        await session.flush()

        # Remove orphan placeholder companies (e.g. 'Hiring Employer (...)', 'India Tech Employer')
        all_companies = (await session.execute(select(Company))).scalars().all()
        bad_company_ids = []
        for comp in all_companies:
            comp_ok, _ = is_valid_walkin_company(comp.name)
            if not comp_ok:
                has_jobs = bool(
                    (await session.execute(select(exists().where(Job.company_id == comp.id)))).scalar()
                )
                if not has_jobs:
                    bad_company_ids.append(comp.id)
        if bad_company_ids:
            await session.execute(delete(Company).where(Company.id.in_(bad_company_ids)))
            deleted_companies = len(bad_company_ids)

        await session.commit()

    return {
        "scanned": scanned,
        "deleted": deleted,
        "deactivated": deactivated,
        "updated_fields": updated_fields,
        "kept_valid": kept_valid,
        "deleted_placeholder_companies": deleted_companies,
    }


if __name__ == "__main__":
    stats = asyncio.run(cleanup_invalid_walkins())
    print("cleanup_invalid_walkins:", stats)
