import logging
from datetime import datetime, timezone
from pathlib import Path

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.models import ReferralRequest, User, UserNotification
from app.db.session import get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/users", tags=["users"])
notifications_router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: UUID
    title: str
    message: str
    link_url: str | None = None
    is_read: bool
    created_at: datetime


@router.delete("/me")
async def delete_my_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Permanently purge user PII and revoke tokens (Apple 5.1.1(v) & Play Data Safety)."""
    active_escrow = (
        await db.execute(
            select(ReferralRequest).where(
                or_(
                    ReferralRequest.candidate_id == current_user.id,
                    ReferralRequest.claimed_by_referrer_id == current_user.id,
                ),
                ReferralRequest.status.in_(
                    ["open_for_referrers", "claimed_in_progress"]
                ),
            )
        )
    ).scalars().first()

    if active_escrow is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Cannot delete account while you have active escrow referrals in flight. "
                "Please wait for completion or 24-hour SLA settlement first."
            ),
        )

    # Delete local resume file if present
    profile = current_user.candidate_profile
    if profile is not None:
        if profile.resume_file_path:
            try:
                Path(profile.resume_file_path).unlink(missing_ok=True)
            except OSError:
                pass
        profile.headline = None
        profile.current_company = None
        profile.total_experience_years = 0.0
        profile.current_location = None
        profile.preferred_locations = []
        profile.skills = []
        profile.linkedin_url = None
        profile.github_url = None
        profile.portfolio_url = None
        profile.resume_file_path = None
        profile.resume_extracted_text = None
        profile.bio_pitch = None
        profile.completion_percentage = 0

    verif = current_user.referrer_verification
    if verif is not None:
        verif.work_email = f"deleted_{current_user.id}@deleted.referhub.invalid"
        verif.work_email_verified = False
        verif.otp_code_hash = None
        verif.otp_expires_at = None
        verif.department_or_title = None
        verif.employee_tenure_years = None
        verif.upi_id = None
        verif.account_holder_name = None
        verif.verification_status = "rejected"

    now = datetime.now(timezone.utc)
    current_user.full_name = "Deleted User"
    current_user.email = f"deleted_{current_user.id}@deleted.referhub.invalid"
    current_user.phone = None
    current_user.password_hash = None
    current_user.wallet_credits_inr = 0
    current_user.is_admin = False
    current_user.is_deleted = True
    current_user.deleted_at = now

    await db.commit()
    logger.warning("[ACCOUNT DELETED] Purged PII and revoked sessions for user %s", current_user.id)
    return {"message": "Your ReferHub account and personal data have been permanently deleted."}


@notifications_router.get("", response_model=list[NotificationOut])
async def list_my_notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[NotificationOut]:
    """Return recent in-app waitlist and referral notifications for the signed-in user."""
    rows = (
        await db.execute(
            select(UserNotification)
            .where(UserNotification.user_id == current_user.id)
            .order_by(UserNotification.created_at.desc())
            .limit(25)
        )
    ).scalars().all()
    return [
        NotificationOut(
            id=n.id,
            title=n.title,
            message=n.message,
            link_url=n.link_url,
            is_read=n.is_read,
            created_at=n.created_at,
        )
        for n in rows
    ]


@notifications_router.post("/{notif_id}/read")
async def mark_notification_read(
    notif_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    notif = (
        await db.execute(
            select(UserNotification).where(
                UserNotification.id == notif_id,
                UserNotification.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if notif is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    await db.commit()
    return {"ok": True}


@notifications_router.post("/read-all")
async def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    from sqlalchemy import update

    await db.execute(
        update(UserNotification)
        .where(
            UserNotification.user_id == current_user.id,
            UserNotification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    await db.commit()
    return {"ok": True}
