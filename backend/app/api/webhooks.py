import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import PaymentTransaction
from app.db.session import get_db
from app.services.apple_iap_service import parse_apple_notification_v2

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])


class AppleNotificationV2Payload(BaseModel):
    signedPayload: str = Field(..., min_length=10)


@router.post("/apple")
async def handle_apple_server_notification(
    payload: AppleNotificationV2Payload,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Handle Apple App Store Server Notifications V2 (REFUND / REVOKE)."""
    event = parse_apple_notification_v2(payload.signedPayload)
    logger.warning(
        "[APPLE WEBHOOK] notificationType=%s subtype=%s tx_id=%s",
        event.notification_type,
        event.subtype,
        event.transaction_id,
    )

    if event.notification_type not in ("REFUND", "REVOKE"):
        return {"status": "ignored", "notification_type": event.notification_type}

    if not event.transaction_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Apple REFUND/REVOKE notification missing transactionId",
        )

    payment = (
        await db.execute(
            select(PaymentTransaction)
            .options(selectinload(PaymentTransaction.referral_request))
            .where(PaymentTransaction.apple_transaction_id == event.transaction_id)
        )
    ).scalar_one_or_none()

    if payment is None:
        return {"status": "not_found", "transaction_id": event.transaction_id}

    now = datetime.now(timezone.utc)
    payment.escrow_status = "refunded_to_candidate"
    payment.refund_id = payment.refund_id or f"apple_rfnd_{uuid.uuid4().hex[:10]}"
    payment.refunded_at = now

    req = payment.referral_request
    if req is not None and req.status in ("open_for_referrers", "claimed_in_progress", "pending_payment"):
        req.status = "expired_refunded"

    await db.commit()
    return {
        "status": "processed",
        "notification_type": event.notification_type,
        "transaction_id": event.transaction_id,
    }
