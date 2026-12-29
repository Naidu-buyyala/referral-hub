"""Nightly retention & stale job cleanup service for ReferHub."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, delete, exists, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import IST_ZONE
from app.db.models import Company, Job, ReferralRequest
from app.db.session import AsyncSessionLocal
from app.services.sla_service import (
    refund_open_requests_for_closed_jobs,
    release_stale_claimed_requests,
)

logger = logging.getLogger(__name__)

UNSEEN_ARCHIVE_DAYS = 30
POSTED_ARCHIVE_DAYS = 45
HARD_PURGE_DAYS = 45


async def run_job_retention_cleanup(session: AsyncSession) -> dict[str, int]:
    """Archive stale jobs (>7d unseen or >45d posted) and purge archived jobs >60d old.

    Never hard-deletes jobs linked to historical `referral_requests` rows so
    escrow/payout audit trails stay intact.
    """
    now = datetime.now(timezone.utc)
    today_date = datetime.now(IST_ZONE).date()
    unseen_cutoff = now - timedelta(days=UNSEEN_ARCHIVE_DAYS)
    posted_cutoff = now - timedelta(days=POSTED_ARCHIVE_DAYS)
    purge_cutoff = now - timedelta(days=HARD_PURGE_DAYS)

    # 1. Mark stale synced jobs or expired past walk-in drives inactive
    archive_stmt = (
        update(Job)
        .where(
            Job.is_active.is_(True),
            or_(
                and_(
                    Job.source_type == "synced_portal",
                    or_(
                        Job.last_seen_at < unseen_cutoff,
                        func.coalesce(Job.posted_at, Job.first_seen_at) < posted_cutoff,
                    ),
                ),
                and_(
                    Job.is_walkin.is_(True),
                    Job.walkin_date.is_not(None),
                    Job.walkin_date < today_date,
                ),
            ),
        )
        .values(is_active=False)
    )
    archive_res = await session.execute(archive_stmt)
    archived_count = int(archive_res.rowcount or 0)

    # 1b. Release 4h stale claims and auto-refund open requests tied to newly closed jobs
    released_claims = await release_stale_claimed_requests(session, commit=False)
    closed_job_refunds = await refund_open_requests_for_closed_jobs(session, commit=False)

    # 2. Hard-delete archived jobs (>45 days old) that have no referral requests attached
    purge_stmt = delete(Job).where(
        Job.is_active.is_(False),
        Job.source_type == "synced_portal",
        func.coalesce(Job.posted_at, Job.first_seen_at) < purge_cutoff,
        ~exists(select(ReferralRequest.id).where(ReferralRequest.job_id == Job.id)),
    )
    purge_res = await session.execute(purge_stmt)
    purged_count = int(purge_res.rowcount or 0)

    # 3. Refresh active job counts cleanly in a single SQL pass
    if archived_count > 0 or purged_count > 0:
        await session.execute(
            text(
                """
                UPDATE companies c
                SET active_jobs_count = COALESCE(sub.cnt, 0)
                FROM (
                    SELECT c2.id, COUNT(j.id)::int AS cnt
                    FROM companies c2
                    LEFT JOIN jobs j ON j.company_id = c2.id AND j.is_active = true
                    GROUP BY c2.id
                ) sub
                WHERE c.id = sub.id AND c.active_jobs_count <> sub.cnt
                """
            )
        )

    await session.commit()
    return {
        "archived": archived_count,
        "purged": purged_count,
        "released_claims": released_claims,
        "closed_job_refunds": closed_job_refunds,
    }


async def nightly_retention_background_loop(
    stop_event: asyncio.Event,
    interval_seconds: int = 86400,
) -> None:
    """Periodic retention task running once shortly after startup and nightly thereafter."""
    while not stop_event.is_set():
        try:
            async with AsyncSessionLocal() as session:
                stats = await run_job_retention_cleanup(session)
                if stats["archived"] or stats["purged"]:
                    logger.info("Nightly retention cleanup finished: %s", stats)
        except Exception as exc:
            logger.warning("Nightly retention cleanup skipped: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
