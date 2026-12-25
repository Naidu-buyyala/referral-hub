import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus
from uuid import UUID

import httpx
from sqlalchemy import and_, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.db.models import Job, ReferralProof, ReferralRequest, User, UserNotification
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)
settings = get_settings()


async def _issue_razorpay_refund(payment_id: str, amount_inr: int) -> str | None:
    """Issue a full Razorpay refund when live/test keys and a real payment_id are present."""
    if (
        not settings.razorpay_enabled
        or not payment_id
        or payment_id.startswith("pay_sandbox_")
    ):
        return None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"https://api.razorpay.com/v1/payments/{payment_id}/refund",
                auth=(settings.razorpay_key_id or "", settings.razorpay_key_secret or ""),
                json={"amount": amount_inr * 100, "speed": "normal"},
            )
            if resp.status_code < 400:
                return str(resp.json().get("id") or "")
            logger.warning(
                "Razorpay refund API returned HTTP %s for payment %s: %s",
                resp.status_code,
                payment_id,
                resp.text[:200],
            )
    except Exception as exc:
        logger.warning("Razorpay refund request failed for %s: %s", payment_id, exc)
    return None


CLAIM_TIMEOUT_HOURS = 4


async def release_stale_claimed_requests(
    db: AsyncSession,
    *,
    commit: bool = False,
) -> int:
    """Release claimed referral requests back to open pool after 4 hours without proof."""
    now = datetime.now(timezone.utc)
    claim_cutoff = now - timedelta(hours=CLAIM_TIMEOUT_HOURS)

    stale_rows = (
        await db.execute(
            select(ReferralRequest)
            .options(
                selectinload(ReferralRequest.job),
                selectinload(ReferralRequest.company),
            )
            .where(
                ReferralRequest.status == "claimed_in_progress",
                ReferralRequest.claimed_at.is_not(None),
                ReferralRequest.claimed_at <= claim_cutoff,
                ~exists(
                    select(ReferralProof.id).where(
                        ReferralProof.referral_request_id == ReferralRequest.id
                    )
                ),
            )
        )
    ).scalars().all()
    if not stale_rows:
        return 0

    stale_meta = {
        req.id: (
            req.candidate_id,
            req.claimed_by_referrer_id,
            req.company.name if req.company else "Target Company",
            req.job.title if req.job else "this role",
        )
        for req in stale_rows
    }

    stmt = (
        update(ReferralRequest)
        .where(
            ReferralRequest.id.in_(list(stale_meta.keys())),
            ReferralRequest.status == "claimed_in_progress",
            ReferralRequest.claimed_at.is_not(None),
            ReferralRequest.claimed_at <= claim_cutoff,
            ~exists(
                select(ReferralProof.id).where(
                    ReferralProof.referral_request_id == ReferralRequest.id
                )
            ),
        )
        .values(
            status="open_for_referrers",
            claimed_by_referrer_id=None,
            claimed_at=None,
        )
        .returning(ReferralRequest.id)
    )
    released_ids = (await db.execute(stmt)).scalars().all()
    if released_ids:
        for rid in released_ids:
            cand_id, ref_id, company_name, job_title = stale_meta[rid]
            db.add(
                UserNotification(
                    user_id=cand_id,
                    title=f"Reopened for Referrers: {company_name}",
                    message=(
                        f"The previous referrer didn't submit proof within {CLAIM_TIMEOUT_HOURS} hours, "
                        f"so your request for '{job_title}' at {company_name} is open again for other "
                        "verified referrers. Your 24-hour SLA guarantee is still active."
                    ),
                    link_url="/my-referrals",
                )
            )
            if ref_id is not None:
                db.add(
                    UserNotification(
                        user_id=ref_id,
                        title=f"Claim Released ({CLAIM_TIMEOUT_HOURS}h Timeout)",
                        message=(
                            f"Your claim for '{job_title}' at {company_name} was returned to the open pool "
                            f"because referral proof wasn't submitted within {CLAIM_TIMEOUT_HOURS} hours."
                        ),
                        link_url="/referrer/inbox",
                    )
                )
        logger.warning(
            "[CLAIM TIMEOUT RELEASE] Released %d claimed requests (>%dh without proof) back to open pool: %s",
            len(released_ids),
            CLAIM_TIMEOUT_HOURS,
            [str(rid) for rid in released_ids],
        )
    if commit and released_ids:
        await db.commit()
    return len(released_ids)


async def refund_open_requests_for_closed_jobs(
    db: AsyncSession,
    closed_job_ids: list[UUID] | None = None,
    *,
    commit: bool = False,
) -> int:
    """Auto-refund unclaimed open requests when their underlying job is marked inactive."""
    now = datetime.now(timezone.utc)
    filters = [
        ReferralRequest.status == "open_for_referrers",
        Job.is_active.is_(False),
    ]
    if closed_job_ids:
        filters.append(ReferralRequest.job_id.in_(closed_job_ids))

    stmt = (
        select(ReferralRequest)
        .join(Job, ReferralRequest.job_id == Job.id)
        .options(
            selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralRequest.job),
            selectinload(ReferralRequest.company),
        )
        .where(and_(*filters))
    )
    affected = (await db.execute(stmt)).scalars().all()
    if not affected:
        return 0

    for req in affected:
        req.status = "refunded_job_closed"
        await db.execute(
            update(User)
            .where(User.id == req.candidate_id)
            .values(wallet_credits_inr=User.wallet_credits_inr + req.fee_amount_inr)
        )
        payment = req.payment_transaction
        if payment is not None and payment.escrow_status == "held_in_escrow":
            payment.escrow_status = "credited_to_wallet"
            payment.refund_id = f"wlt_closed_{uuid.uuid4().hex[:12]}"
            payment.refunded_at = now

        company_name = req.company.name if req.company else "Target Company"
        job_title = req.job.title if req.job else "this role"
        db.add(
            UserNotification(
                user_id=req.candidate_id,
                title=f"Auto-Refunded ₹{req.fee_amount_inr}: Role Closed",
                message=(
                    f"{company_name} closed '{job_title}' before a referrer claimed your request. "
                    f"₹{req.fee_amount_inr} has been credited to your ReferHub Wallet for instant reuse."
                ),
                link_url=f"/verified-jobs?company_or_role={quote_plus(company_name)}&use_wallet=true",
            )
        )
        logger.warning(
            "[DEAD-JOB AUTO-REFUND] Request %s refunded %s INR to wallet of candidate %s because job %s became inactive",
            req.id,
            req.fee_amount_inr,
            req.candidate_id,
            req.job_id,
        )

    if commit:
        await db.commit()
    return len(affected)


async def process_expired_sla_requests(db: AsyncSession) -> int:
    """Release 4h stale claims, auto-refund closed-job requests, and expire 24h SLA requests."""
    released_claims = await release_stale_claimed_requests(db, commit=False)
    closed_job_refunds = await refund_open_requests_for_closed_jobs(db, commit=False)

    now = datetime.now(timezone.utc)
    stmt = (
        select(ReferralRequest)
        .options(
            selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralRequest.candidate),
            selectinload(ReferralRequest.company),
            selectinload(ReferralRequest.job),
        )
        .where(
            ReferralRequest.status.in_(["open_for_referrers", "claimed_in_progress"]),
            ReferralRequest.expires_at.is_not(None),
            ReferralRequest.expires_at <= now,
        )
    )
    expired_requests = (await db.execute(stmt)).scalars().all()
    if not expired_requests:
        if released_claims or closed_job_refunds:
            await db.commit()
        return released_claims + closed_job_refunds

    for req in expired_requests:
        payment = req.payment_transaction
        candidate = req.candidate

        if payment is not None and payment.gateway in ("apple_iap", "wallet_credit"):
            # Apple IAP / Wallet orders credit ReferHub wallet immediately so user can retry on any platform
            req.status = "expired_credited"
            if candidate is not None:
                candidate.wallet_credits_inr += req.fee_amount_inr
            if payment.escrow_status == "held_in_escrow":
                payment.escrow_status = "credited_to_wallet"
                payment.refund_id = f"wlt_{uuid.uuid4().hex[:14]}"
                payment.refunded_at = now
            db.add(
                UserNotification(
                    user_id=req.candidate_id,
                    title=f"24h SLA Credit: ₹{req.fee_amount_inr} Added to Wallet",
                    message=(
                        f"No referrer claimed your {req.company.name if req.company else ''} request "
                        f"for '{req.job.title if req.job else 'this role'}' within 24 hours. "
                        f"₹{req.fee_amount_inr} has been credited to your ReferHub Wallet."
                    ),
                    link_url="/my-referrals",
                )
            )
            logger.warning(
                "[SLA AUTO-CREDIT] Request %s (%s) expired -> credited %s INR to wallet of candidate %s",
                req.id,
                payment.gateway,
                req.fee_amount_inr,
                req.candidate_id,
            )
        else:
            req.status = "expired_refunded"
            if payment is not None and payment.escrow_status == "held_in_escrow":
                gateway_refund_id: str | None = None
                if payment.gateway == "razorpay" and payment.gateway_payment_id:
                    gateway_refund_id = await _issue_razorpay_refund(
                        payment.gateway_payment_id, payment.amount_inr
                    )
                payment.escrow_status = "refunded_to_candidate"
                payment.refund_id = gateway_refund_id or f"rfnd_{uuid.uuid4().hex[:14]}"
                payment.refunded_at = now
            db.add(
                UserNotification(
                    user_id=req.candidate_id,
                    title=f"24h SLA Refund: ₹{req.fee_amount_inr} Initiated",
                    message=(
                        f"No referrer claimed your {req.company.name if req.company else ''} request "
                        f"for '{req.job.title if req.job else 'this role'}' within 24 hours. "
                        f"Your refund of ₹{req.fee_amount_inr} has been initiated."
                    ),
                    link_url="/my-referrals",
                )
            )
            logger.warning(
                "[SLA AUTO-REFUND] Request %s expired at %s -> refunded %s INR to candidate %s",
                req.id,
                req.expires_at,
                req.fee_amount_inr,
                req.candidate_id,
            )

    await db.commit()
    return len(expired_requests) + released_claims + closed_job_refunds


async def sla_refund_background_loop(
    stop_event: asyncio.Event, interval_seconds: int = 30
) -> None:
    """Periodic background task scanning for 24-hour SLA expirations."""
    while not stop_event.is_set():
        try:
            async with AsyncSessionLocal() as session:
                processed_count = await process_expired_sla_requests(session)
                if processed_count:
                    logger.info(
                        "[SLA WORKER] Processed %d expired referral requests",
                        processed_count,
                    )
        except Exception as exc:
            logger.warning("[SLA WORKER] Iteration skipped: %s", exc)

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            continue
