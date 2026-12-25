from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin_user
from app.api.referrals import _load_full_referral, _serialize_referral
from app.core.config import get_settings
from app.core.security import get_current_user
from app.db.models import (
    PaymentTransaction,
    PayoutLedger,
    ReferralProof,
    ReferralRequest,
    User,
    UserNotification,
)
from app.db.session import get_db
from app.schemas.payout import (
    AdminProofActionResponse,
    AdminProofQueueItem,
    AdminRejectProofRequest,
    CandidateFeedbackRequest,
)
from app.schemas.referral import ReferralRequestOut

settings = get_settings()
router = APIRouter(tags=["proofs"])

PROOFS_DIR = Path(__file__).resolve().parents[2] / "uploads" / "proofs"
MAX_PROOF_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".pdf"}
IST_OFFSET = timezone(timedelta(hours=5, minutes=30))
PLATFORM_FEE_INR = 100


def compute_upcoming_saturday(dt: datetime) -> date:
    """Compute upcoming Saturday date (IST) from an approval timestamp."""
    dt_ist = dt.astimezone(IST_OFFSET).date()
    days_until_sat = (5 - dt_ist.weekday()) % 7
    return dt_ist + timedelta(days=days_until_sat)


def _proof_public_url(path_str: str) -> str:
    from app.core.security import sign_upload_url

    return sign_upload_url("proofs", Path(path_str).name)


@router.post("/api/v1/referrals/{request_id}/submit-proof", response_model=ReferralRequestOut)
async def submit_referral_proof(
    request_id: UUID,
    proof_file: UploadFile = File(...),
    internal_portal_reference_id: str | None = Form(default=None),
    referrer_notes: str | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Upload referral confirmation screenshot/PDF and pause the 24h SLA refund timer."""
    req = await _load_full_referral(db, request_id)
    if req.claimed_by_referrer_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the referrer who claimed this request can submit proof.",
        )
    if req.status != "claimed_in_progress":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot submit proof when request status is '{req.status}'.",
        )

    filename = proof_file.filename or "proof.png"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PNG, JPG, JPEG, or PDF proof files are accepted.",
        )

    content = await proof_file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded proof file is empty.",
        )
    if len(content) > MAX_PROOF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Proof file exceeds the 5 MB size limit.",
        )

    PROOFS_DIR.mkdir(parents=True, exist_ok=True)
    dest_name = f"{req.id.hex[:12]}_{uuid.uuid4().hex[:8]}{ext}"
    dest_path = PROOFS_DIR / dest_name
    dest_path.write_bytes(content)

    now = datetime.now(timezone.utc)
    existing_proof = (
        await db.execute(
            select(ReferralProof).where(ReferralProof.referral_request_id == req.id)
        )
    ).scalar_one_or_none()

    if existing_proof is None:
        proof = ReferralProof(
            referral_request_id=req.id,
            referrer_id=current_user.id,
            proof_screenshot_path=str(dest_path),
            internal_portal_reference_id=(
                internal_portal_reference_id.strip() if internal_portal_reference_id else None
            ),
            referrer_notes=referrer_notes.strip() if referrer_notes else None,
            review_status="pending_admin_review",
            rejection_reason=None,
            submitted_at=now,
            reviewed_at=None,
            reviewed_by_admin_id=None,
        )
        db.add(proof)
    else:
        existing_proof.proof_screenshot_path = str(dest_path)
        existing_proof.internal_portal_reference_id = (
            internal_portal_reference_id.strip() if internal_portal_reference_id else None
        )
        existing_proof.referrer_notes = referrer_notes.strip() if referrer_notes else None
        existing_proof.review_status = "pending_admin_review"
        existing_proof.rejection_reason = None
        existing_proof.submitted_at = now
        existing_proof.reviewed_at = None
        existing_proof.reviewed_by_admin_id = None

    req.status = "referral_submitted"
    req.submitted_at = now
    ref_full = await _load_full_referral(db, req.id)
    db.add(
        UserNotification(
            user_id=ref_full.candidate_id,
            title=f"Referral Proof Submitted: {ref_full.company.name}",
            message=(
                f"Proof was uploaded for '{ref_full.job.title}'. Watch your email/spam "
                f"for the official portal invite and confirm once received."
            ),
            link_url="/my-referrals",
        )
    )
    await db.commit()

    refreshed = await _load_full_referral(db, req.id)
    return _serialize_referral(refreshed, include_candidate=True, include_referrer=True)


@router.post("/api/v1/referrals/{request_id}/candidate-feedback", response_model=ReferralRequestOut)
async def submit_candidate_feedback(
    request_id: UUID,
    payload: CandidateFeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Allow the candidate to confirm official company email receipt or report an issue."""
    req = await _load_full_referral(db, request_id)
    if req.candidate_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the requesting candidate can submit feedback.",
        )
    if req.proof is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No referral proof has been submitted yet.",
        )

    req.proof.candidate_confirmed = payload.confirmed_email_received
    req.proof.candidate_issue_note = (
        payload.issue_note.strip() if payload.issue_note else None
    )
    await db.commit()

    refreshed = await _load_full_referral(db, req.id)
    return _serialize_referral(refreshed, include_referrer=True)


@router.get("/api/v1/admin/proofs", response_model=list[AdminProofQueueItem])
async def list_admin_proofs(
    status_filter: str = Query(default="pending_admin_review", alias="status"),
    _admin: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> list[AdminProofQueueItem]:
    """List submitted referral proofs for admin review and escrow settlement."""

    stmt = (
        select(ReferralProof)
        .options(
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.job),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.company),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.candidate),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralProof.referrer).selectinload(User.referrer_verification),
        )
        .order_by(ReferralProof.submitted_at.desc())
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(ReferralProof.review_status == status_filter)

    proofs = (await db.execute(stmt)).scalars().all()
    items: list[AdminProofQueueItem] = []
    for p in proofs:
        req = p.referral_request
        verif = p.referrer.referrer_verification
        payment = req.payment_transaction
        items.append(
            AdminProofQueueItem(
                id=p.id,
                referral_request_id=req.id,
                review_status=p.review_status,
                proof_url=_proof_public_url(p.proof_screenshot_path),
                proof_filename=Path(p.proof_screenshot_path).name,
                internal_portal_reference_id=p.internal_portal_reference_id,
                referrer_notes=p.referrer_notes,
                rejection_reason=p.rejection_reason,
                candidate_confirmed=p.candidate_confirmed,
                candidate_issue_note=p.candidate_issue_note,
                submitted_at=p.submitted_at,
                reviewed_at=p.reviewed_at,
                company_name=req.company.name,
                job_title=req.job.title,
                job_apply_url=req.job.apply_url,
                fee_amount_inr=req.fee_amount_inr,
                escrow_status=payment.escrow_status if payment else "unknown",
                candidate_name=req.candidate.full_name,
                candidate_email=req.candidate.email,
                referrer_name=p.referrer.full_name,
                referrer_work_email=verif.work_email if verif else p.referrer.email,
                referrer_title=verif.department_or_title if verif else None,
                referrer_upi_id=verif.upi_id if verif else None,
            )
        )
    return items


@router.post("/api/v1/admin/proofs/{proof_id}/approve", response_model=AdminProofActionResponse)
async def approve_referral_proof(
    proof_id: UUID,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> AdminProofActionResponse:
    """Approve proof, release escrow, and schedule referrer payout for next Saturday."""

    stmt = (
        select(ReferralProof)
        .options(
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.payout_entry),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.company),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.job),
        )
        .where(ReferralProof.id == proof_id)
    )
    proof = (await db.execute(stmt)).scalar_one_or_none()
    if proof is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referral proof not found")

    if proof.review_status == "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Proof is already approved and scheduled for payout.",
        )

    req = proof.referral_request
    payment: PaymentTransaction | None = req.payment_transaction
    if payment is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Associated payment transaction not found.",
        )

    now = datetime.now(timezone.utc)
    proof.review_status = "approved"
    proof.reviewed_by_admin_id = admin_user.id
    proof.reviewed_at = now
    proof.rejection_reason = None

    payment.escrow_status = "released_to_payout"
    req.status = "referral_submitted"

    gross = int(payment.amount_inr)
    platform_fee = min(PLATFORM_FEE_INR, gross)
    net_payout = max(0, gross - platform_fee)
    sat_date = compute_upcoming_saturday(now)

    if req.payout_entry is None:
        ledger = PayoutLedger(
            referrer_id=proof.referrer_id,
            referral_request_id=req.id,
            payment_transaction_id=payment.id,
            gross_amount_inr=gross,
            platform_fee_inr=platform_fee,
            net_payout_inr=net_payout,
            payout_batch_saturday=sat_date,
            payout_status="scheduled_for_saturday",
        )
        db.add(ledger)

    company_name = req.company.name if req.company else "Target Company"
    job_title = req.job.title if req.job else "your role"
    db.add(
        UserNotification(
            user_id=req.candidate_id,
            title=f"Referral Verified: {company_name}",
            message=(
                f"Admin verified your referral proof for '{job_title}'. "
                f"Check your email/spam for the company referral link."
            ),
            link_url="/my-referrals",
        )
    )
    db.add(
        UserNotification(
            user_id=proof.referrer_id,
            title=f"Proof Approved: ₹{net_payout} Scheduled",
            message=(
                f"Your referral proof for '{job_title}' at {company_name} is approved. "
                f"₹{net_payout} is scheduled for the Saturday ({sat_date}) payout batch."
            ),
            link_url="/referrer/earnings",
        )
    )

    await db.commit()

    return AdminProofActionResponse(
        message=f"Proof approved! Escrow released and ₹{net_payout} scheduled for Saturday ({sat_date}).",
        proof_id=proof.id,
        review_status=proof.review_status,
        escrow_status=payment.escrow_status,
        payout_batch_saturday=sat_date,
        net_payout_inr=net_payout,
    )


@router.post("/api/v1/admin/proofs/{proof_id}/reject", response_model=AdminProofActionResponse)
async def reject_referral_proof(
    proof_id: UUID,
    payload: AdminRejectProofRequest,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> AdminProofActionResponse:
    """Reject proof with reason and return request to claimed_in_progress for re-upload."""

    stmt = (
        select(ReferralProof)
        .options(
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.company),
            selectinload(ReferralProof.referral_request).selectinload(ReferralRequest.job),
        )
        .where(ReferralProof.id == proof_id)
    )
    proof = (await db.execute(stmt)).scalar_one_or_none()
    if proof is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referral proof not found")

    if proof.review_status == "approved":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot reject an already approved proof.",
        )

    now = datetime.now(timezone.utc)
    proof.review_status = "rejected_resubmit_required"
    proof.rejection_reason = payload.rejection_reason.strip()
    proof.reviewed_by_admin_id = admin_user.id
    proof.reviewed_at = now

    req = proof.referral_request
    req.status = "claimed_in_progress"
    # Give at least a 2-hour grace window so SLA worker doesn't immediately refund before re-upload
    if req.expires_at is None or req.expires_at < now + timedelta(hours=2):
        req.expires_at = now + timedelta(hours=2)

    company_name = req.company.name if req.company else "Target Company"
    job_title = req.job.title if req.job else "this role"
    db.add(
        UserNotification(
            user_id=proof.referrer_id,
            title=f"Action Needed: Resubmit Proof ({company_name})",
            message=(
                f"Proof for '{job_title}' was rejected: {proof.rejection_reason}. "
                f"Please re-upload valid proof within 2 hours."
            ),
            link_url="/referrer/inbox",
        )
    )

    await db.commit()

    payment = req.payment_transaction
    return AdminProofActionResponse(
        message="Proof rejected. Request returned to referrer for proof re-submission.",
        proof_id=proof.id,
        review_status=proof.review_status,
        escrow_status=payment.escrow_status if payment else "held_in_escrow",
    )
