"""Waitlist demand & unlock notification helpers for zero-referrer companies."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Company, CompanyWaitlist, UserNotification

logger = logging.getLogger(__name__)


async def notify_company_waitlist(db: AsyncSession, company: Company) -> int:
    """Create in-app notifications & email log alerts for all unnotified waitlisted candidates."""
    rows = (
        await db.execute(
            select(CompanyWaitlist)
            .options(selectinload(CompanyWaitlist.user))
            .where(
                CompanyWaitlist.company_id == company.id,
                CompanyWaitlist.notify_enabled.is_(True),
                CompanyWaitlist.notified_at.is_(None),
            )
        )
    ).scalars().all()

    if not rows:
        return 0

    now = datetime.now(timezone.utc)
    title = f"Referrals Now Live at {company.name}!"
    message = (
        f"A verified {company.name} employee just joined ReferHub. "
        f"You can now request a 24-hour SLA referral for active {company.name} openings."
    )
    link_url = f"/verified-jobs?company={company.slug}"

    notified_count = 0
    for wl in rows:
        db.add(
            UserNotification(
                user_id=wl.user_id,
                title=title,
                message=message,
                link_url=link_url,
                is_read=False,
            )
        )
        wl.notified_at = now
        notified_count += 1
        if wl.user is not None:
            logger.warning(
                "[ReferHub Waitlist Alert] To %s: %s (%s)",
                wl.user.email,
                title,
                link_url,
            )

    return notified_count
