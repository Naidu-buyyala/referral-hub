from datetime import date, datetime, timezone
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin_user
from app.api.proofs import compute_upcoming_saturday
from app.core.security import get_current_user
from app.db.models import PayoutLedger, ReferralRequest, ReferrerVerification, User
from app.db.session import get_db
from app.schemas.payout import (
    AdminPayoutBatchSummary,
    PayoutLedgerItemOut,
    ReferrerEarningsResponse,
    SettleBatchRequest,
    SettleBatchResponse,
    UpiDetailsOut,
    UpiUpdateRequest,
)

router = APIRouter(tags=["payouts"])


@router.get("/api/v1/payouts/my-earnings", response_model=ReferrerEarningsResponse)
async def get_my_earnings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferrerEarningsResponse:
    """Return referrer's scheduled Saturday payout, paid history, UPI settings, and ledger."""
    verif = (
        await db.execute(
            select(ReferrerVerification).where(ReferrerVerification.user_id == current_user.id)
        )
    ).scalar_one_or_none()

    stmt = (
        select(PayoutLedger)
        .options(
            selectinload(PayoutLedger.referral_request).selectinload(ReferralRequest.job),
            selectinload(PayoutLedger.referral_request).selectinload(ReferralRequest.company),
            selectinload(PayoutLedger.referral_request).selectinload(ReferralRequest.candidate),
        )
        .where(PayoutLedger.referrer_id == current_user.id)
        .order_by(PayoutLedger.created_at.desc())
    )
    entries = (await db.execute(stmt)).scalars().all()

    scheduled_total = 0
    paid_total = 0
    fee_total = 0
    gross_total = 0
    ledger_items: list[PayoutLedgerItemOut] = []

    for row in entries:
        req = row.referral_request
        fee_total += row.platform_fee_inr
        gross_total += row.gross_amount_inr
        if row.payout_status == "scheduled_for_saturday":
            scheduled_total += row.net_payout_inr
        elif row.payout_status == "paid_out":
            paid_total += row.net_payout_inr

        ledger_items.append(
            PayoutLedgerItemOut(
                id=row.id,
                referral_request_id=row.referral_request_id,
                candidate_name=req.candidate.full_name,
                company_name=req.company.name,
                job_title=req.job.title,
                gross_amount_inr=row.gross_amount_inr,
                platform_fee_inr=row.platform_fee_inr,
                net_payout_inr=row.net_payout_inr,
                payout_batch_saturday=row.payout_batch_saturday,
                payout_status=row.payout_status,
                payout_reference_utr=row.payout_reference_utr,
                paid_out_at=row.paid_out_at,
                created_at=row.created_at,
            )
        )

    return ReferrerEarningsResponse(
        upcoming_saturday=compute_upcoming_saturday(datetime.now(timezone.utc)),
        scheduled_saturday_payout_inr=scheduled_total,
        total_paid_out_inr=paid_total,
        total_platform_fee_inr=fee_total,
        total_gross_inr=gross_total,
        upi_details=UpiDetailsOut(
            upi_id=verif.upi_id if verif else None,
            account_holder_name=verif.account_holder_name if verif else None,
        ),
        ledger=ledger_items,
    )


@router.put("/api/v1/payouts/upi", response_model=UpiDetailsOut)
async def update_referrer_upi(
    payload: UpiUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UpiDetailsOut:
    """Save verified referrer's UPI ID & account holder name for Saturday payouts."""
    verif = (
        await db.execute(
            select(ReferrerVerification).where(ReferrerVerification.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if verif is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Complete referrer corporate verification before adding UPI payout details.",
        )

    if "@" not in payload.upi_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid UPI ID (e.g. name@okicici or 9876543210@ybl).",
        )

    verif.upi_id = payload.upi_id.strip()
    verif.account_holder_name = payload.account_holder_name.strip()
    await db.commit()

    return UpiDetailsOut(
        upi_id=verif.upi_id,
        account_holder_name=verif.account_holder_name,
    )


@router.get("/api/v1/admin/payouts/batches", response_model=list[AdminPayoutBatchSummary])
async def list_admin_payout_batches(
    _admin: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> list[AdminPayoutBatchSummary]:
    """Group all payout_ledger entries by Saturday payout batch date."""

    entries = (
        await db.execute(
            select(PayoutLedger).order_by(PayoutLedger.payout_batch_saturday.desc())
        )
    ).scalars().all()

    grouped: dict[date, list[PayoutLedger]] = {}
    for entry in entries:
        grouped.setdefault(entry.payout_batch_saturday, []).append(entry)

    batches: list[AdminPayoutBatchSummary] = []
    for sat_date, rows in grouped.items():
        referrer_ids = {r.referrer_id for r in rows}
        scheduled_cnt = sum(1 for r in rows if r.payout_status == "scheduled_for_saturday")
        paid_cnt = sum(1 for r in rows if r.payout_status == "paid_out")
        gross = sum(r.gross_amount_inr for r in rows)
        platform_rev = sum(r.platform_fee_inr for r in rows)
        net = sum(r.net_payout_inr for r in rows)

        if scheduled_cnt == 0 and paid_cnt > 0:
            batch_status = "settled"
        elif paid_cnt > 0 and scheduled_cnt > 0:
            batch_status = "partially_settled"
        else:
            batch_status = "pending_settlement"

        batches.append(
            AdminPayoutBatchSummary(
                payout_batch_saturday=sat_date,
                referrers_count=len(referrer_ids),
                entries_count=len(rows),
                scheduled_count=scheduled_cnt,
                paid_out_count=paid_cnt,
                total_gross_inr=gross,
                total_platform_revenue_inr=platform_rev,
                total_net_payout_inr=net,
                batch_status=batch_status,  # type: ignore[arg-type]
            )
        )

    return batches


@router.post("/api/v1/admin/payouts/settle-batch", response_model=SettleBatchResponse)
async def settle_saturday_payout_batch(
    payload: SettleBatchRequest,
    _admin: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> SettleBatchResponse:
    """Settle all scheduled_for_saturday entries for a Saturday batch with UTRs."""

    stmt = select(PayoutLedger).where(
        PayoutLedger.payout_batch_saturday == payload.payout_batch_saturday,
        PayoutLedger.payout_status == "scheduled_for_saturday",
    )
    rows = (await db.execute(stmt)).scalars().all()
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No pending scheduled payouts found for Saturday {payload.payout_batch_saturday}.",
        )

    now = datetime.now(timezone.utc)
    utrs: list[str] = []
    total_settled = 0
    prefix = payload.utr_prefix.strip().upper()

    for idx, row in enumerate(rows, start=1):
        utr = f"{prefix}{now.strftime('%y%m%d')}{idx:02d}{uuid.uuid4().hex[:4].upper()}"
        row.payout_status = "paid_out"
        row.payout_reference_utr = utr
        row.paid_out_at = now
        utrs.append(utr)
        total_settled += row.net_payout_inr

    await db.commit()

    return SettleBatchResponse(
        message=f"Settled {len(rows)} payout(s) totaling ₹{total_settled} for {payload.payout_batch_saturday}.",
        payout_batch_saturday=payload.payout_batch_saturday,
        settled_count=len(rows),
        total_settled_inr=total_settled,
        utr_references=utrs,
    )
