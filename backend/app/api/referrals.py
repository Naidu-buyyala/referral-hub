import hashlib
import hmac
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config.companies_registry import COMPANIES_BY_SLUG
from app.api.deps import require_non_admin_user
from app.core.config import get_settings
from app.core.security import get_current_user
from app.db.models import (
    CandidateProfile,
    Company,
    Job,
    PaymentTransaction,
    ReferralRequest,
    ReferrerVerification,
    User,
    UserNotification,
)
from app.db.repository import ensure_company
from app.db.session import get_db
from app.fetchers.utils import (
    classify_normalized_role,
    extract_skills,
    normalize_india_locations,
    normalize_workplace_type,
)
from app.schemas.referral import (
    CandidateSnapshotForReferrer,
    ClaimedReferrerSummary,
    ConfirmAppleIapRequest,
    ConfirmPaymentRequest,
    CreateOrderRequest,
    CreateOrderResponse,
    CustomJobPreviewRequest,
    GeneratePitchRequest,
    GeneratePitchResponse,
    MatchPreviewOut,
    PaymentTransactionOut,
    PayWithWalletRequest,
    ReferralProofSummaryOut,
    ReferralRequestOut,
)
from app.schemas.job import RawJobPosting
from app.services.apple_iap_service import verify_storekit2_transaction
from app.services.custom_job_service import (
    inspect_career_url,
    validate_company_career_url,
)
from app.services.job_ingestion_service import normalize_and_upsert_job
from app.services.match_scorer import compute_match_score
from app.services.pitch_service import generate_referrer_endorsement_pitch
from app.services.profile_service import (
    calculate_completion_percentage,
    extract_text_from_pdf,
)
from app.services.sla_service import process_expired_sla_requests

logger = logging.getLogger(__name__)
settings = get_settings()
RESUMES_DIR = Path(__file__).resolve().parents[2] / "uploads" / "resumes"


def _resolve_user_resume_snapshot(
    current_user: User,
    profile: CandidateProfile,
    requested_resume_url: str | None,
) -> tuple[str | None, str | None]:
    """Validate and resolve a user-owned resume PDF path & extracted text for this request."""
    if requested_resume_url and requested_resume_url.strip():
        filename = Path(urlparse(requested_resume_url.strip()).path).name
        if filename and filename.startswith(f"{current_user.id}_"):
            candidate_path = (RESUMES_DIR / filename).resolve()
            if candidate_path.is_file() and candidate_path.parent == RESUMES_DIR.resolve():
                if profile.resume_file_path and Path(profile.resume_file_path).name == filename:
                    return str(candidate_path), profile.resume_extracted_text
                try:
                    extracted = extract_text_from_pdf(candidate_path.read_bytes())
                except Exception:
                    extracted = profile.resume_extracted_text
                return str(candidate_path), extracted
    return profile.resume_file_path, profile.resume_extracted_text

router = APIRouter(prefix="/api/v1/referrals", tags=["referrals"])


def _require_completed_profile(user: User) -> CandidateProfile:
    profile = user.candidate_profile
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Complete your candidate profile (>=80%) before requesting a referral.",
        )
    pct = calculate_completion_percentage(profile)
    if pct < 80:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Profile completion is {pct}%. At least 80% is required to request a referral.",
        )
    return profile


def _require_approved_referrer(user: User) -> ReferrerVerification:
    verif = user.referrer_verification
    if verif is None or verif.verification_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only Approved Verified Referrers can access the referrer inbox.",
        )
    return verif


def _serialize_payment(payment: PaymentTransaction | None) -> PaymentTransactionOut | None:
    if payment is None:
        return None
    return PaymentTransactionOut(
        id=payment.id,
        gateway=payment.gateway,
        gateway_order_id=payment.gateway_order_id,
        gateway_payment_id=payment.gateway_payment_id,
        apple_transaction_id=payment.apple_transaction_id,
        apple_product_id=payment.apple_product_id,
        amount_inr=payment.amount_inr,
        currency=payment.currency,
        escrow_status=payment.escrow_status,
        refund_id=payment.refund_id,
        refunded_at=payment.refunded_at,
        created_at=payment.created_at,
    )


def _compute_remaining_seconds(req: ReferralRequest) -> int | None:
    if req.expires_at is None or req.status not in ("open_for_referrers", "claimed_in_progress"):
        return None
    delta = (req.expires_at - datetime.now(timezone.utc)).total_seconds()
    return max(0, int(delta))


def _serialize_referral(
    req: ReferralRequest,
    *,
    include_candidate: bool = False,
    include_referrer: bool = False,
) -> ReferralRequestOut:
    claimed_ref_summary: ClaimedReferrerSummary | None = None
    if (
        include_referrer
        and req.status in ("claimed_in_progress", "referral_submitted")
        and req.claimed_by_referrer is not None
    ):
        ref_user = req.claimed_by_referrer
        ref_verif = ref_user.referrer_verification
        claimed_ref_summary = ClaimedReferrerSummary(
            id=ref_user.id,
            full_name=ref_user.full_name,
            department_or_title=ref_verif.department_or_title if ref_verif else None,
            company_name=req.company.name,
        )

    cand_snapshot: CandidateSnapshotForReferrer | None = None
    if include_candidate and req.candidate is not None:
        from app.core.security import sign_upload_url

        cand_user = req.candidate
        prof = cand_user.candidate_profile
        effective_path = req.resume_file_path or (prof.resume_file_path if prof else None)
        resume_fn = Path(effective_path).name if effective_path else None
        effective_text = req.resume_extracted_text or (prof.resume_extracted_text if prof else None)
        is_claimed_or_later = req.status in (
            "claimed_in_progress",
            "referral_submitted",
            "approved",
            "completed",
        )
        cand_snapshot = CandidateSnapshotForReferrer(
            full_name=cand_user.full_name,
            email=cand_user.email if is_claimed_or_later else None,
            phone=cand_user.phone if is_claimed_or_later else None,
            headline=prof.headline if prof else None,
            current_company=prof.current_company if prof else None,
            total_experience_years=prof.total_experience_years if prof else 0.0,
            current_location=prof.current_location if prof else None,
            notice_period=(getattr(prof, "notice_period", None) or "30_days") if prof else "30_days",
            skills=list(prof.skills or []) if prof else [],
            linkedin_url=prof.linkedin_url if prof else None,
            github_url=prof.github_url if prof else None,
            portfolio_url=prof.portfolio_url if prof else None,
            resume_filename=resume_fn,
            resume_url=sign_upload_url("resumes", resume_fn) if resume_fn else None,
            resume_extracted_text=effective_text,
        )

    proof_summary: ReferralProofSummaryOut | None = None
    if req.proof is not None:
        from app.core.security import sign_upload_url

        proof_filename = Path(req.proof.proof_screenshot_path).name
        proof_summary = ReferralProofSummaryOut(
            id=req.proof.id,
            proof_url=sign_upload_url("proofs", proof_filename),
            internal_portal_reference_id=req.proof.internal_portal_reference_id,
            referrer_notes=req.proof.referrer_notes,
            review_status=req.proof.review_status,
            rejection_reason=req.proof.rejection_reason,
            candidate_confirmed=req.proof.candidate_confirmed,
            candidate_issue_note=req.proof.candidate_issue_note,
            submitted_at=req.proof.submitted_at,
            reviewed_at=req.proof.reviewed_at,
        )

    return ReferralRequestOut(
        id=req.id,
        job_id=req.job_id,
        company_id=req.company_id,
        company_name=req.company.name,
        company_slug=req.company.slug,
        external_job_id=req.job.external_job_id,
        job_source_type=req.job.source_type,
        job_title=req.job.title,
        job_locations=list(req.job.locations or []),
        job_apply_url=req.job.apply_url,
        normalized_role=req.job.normalized_role,
        status=req.status,
        candidate_pitch=req.candidate_pitch,
        endorsement_pitch=req.endorsement_pitch,
        match_score=req.match_score,
        matched_skills=list(req.matched_skills or []),
        missing_skills=list(req.missing_skills or []),
        fee_amount_inr=req.fee_amount_inr,
        referrer_payout_inr=(
            (
                150 if (req.fee_amount_inr or 0) >= 199
                else 110 if (req.fee_amount_inr or 0) >= 149
                else 70
            )
            if include_candidate
            else None
        ),
        ats_verified=bool(getattr(req, "_ats_verified", False)),
        job_resume_id=req.job_resume_id,
        skip_reason=req.skip_reason,
        expires_at=req.expires_at,
        remaining_seconds=_compute_remaining_seconds(req),
        claimed_at=req.claimed_at,
        submitted_at=req.submitted_at,
        created_at=req.created_at,
        payment=_serialize_payment(req.payment_transaction),
        claimed_referrer=claimed_ref_summary,
        candidate=cand_snapshot,
        proof=proof_summary,
    )


async def _load_full_referral(db: AsyncSession, request_id: UUID) -> ReferralRequest:
    stmt = (
        select(ReferralRequest)
        .options(
            selectinload(ReferralRequest.job),
            selectinload(ReferralRequest.company),
            selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralRequest.proof),
            selectinload(ReferralRequest.candidate).selectinload(User.candidate_profile),
            selectinload(ReferralRequest.claimed_by_referrer).selectinload(User.referrer_verification),
        )
        .where(ReferralRequest.id == request_id)
        .execution_options(populate_existing=True)
    )
    return (await db.execute(stmt)).scalar_one()


async def _build_match_preview(
    db: AsyncSession,
    profile: CandidateProfile,
    job: Job,
    company: Company,
    *,
    user: User | None = None,
) -> MatchPreviewOut:
    from app.db.models import JobResume

    tailored_sections = None
    if user is not None:
        jr_sec = (
            await db.execute(
                select(JobResume.tailored_sections).where(
                    JobResume.user_id == user.id,
                    JobResume.job_id == job.id,
                )
            )
        ).scalar_one_or_none()
        if isinstance(jr_sec, dict):
            tailored_sections = jr_sec

    match = compute_match_score(
        profile,
        job,
        user=user,
        tailored_sections=tailored_sections,
    )
    ref_count = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.company_id == company.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one()
        or 0
    )
    default_pitch = (
        profile.bio_pitch
        or f"Hi! I'm interested in the {job.title} role at {company.name}. "
        f"I have {profile.total_experience_years} years of experience."
    )
    return MatchPreviewOut(
        job_id=job.id,
        company_id=company.id,
        company_name=company.name,
        external_job_id=job.external_job_id,
        source_type=job.source_type,
        job_title=job.title,
        normalized_role=job.normalized_role,
        locations=list(job.locations or []),
        experience_label=job.experience_label,
        match_score=match.match_score,
        matched_skills=match.matched_skills,
        missing_skills=match.missing_skills,
        summary_reason=match.summary_reason,
        verified_referrers_count=ref_count,
        fee_amount_inr=int(getattr(company, "referral_fee_inr", None) or settings.referral_fee_inr),
        default_pitch=default_pitch,
    )


def _ensure_not_walkin_job(job: Job | None) -> None:
    """Reject paid referral / escrow operations on free community walk-in drives."""
    if job is not None and bool(job.is_walkin):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walk-in drives are free community listings and do not require paid referral requests.",
        )


@router.get("/preview-match/{job_id}", response_model=MatchPreviewOut)
async def preview_match(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MatchPreviewOut:
    """Check >=80% profile gate and compute candidate-to-job match score."""
    profile = _require_completed_profile(current_user)

    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == job_id, Job.is_active.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active job not found")

    job, company = row
    _ensure_not_walkin_job(job)
    return await _build_match_preview(db, profile, job, company, user=current_user)


@router.post("/generate-pitch", response_model=GeneratePitchResponse)
async def generate_referral_endorsement_pitch(
    payload: GeneratePitchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> GeneratePitchResponse:
    """Generate a 2-3 sentence 3rd-person ATS endorsement pitch + top matched/missing keywords."""
    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == payload.job_id, Job.is_active.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active job not found")
    job, company = row
    _ensure_not_walkin_job(job)

    profile = current_user.candidate_profile
    if profile is None:
        from app.services.match_scorer import MatchScoreResult

        match = MatchScoreResult(
            match_score=0,
            matched_skills=[],
            missing_skills=list(job.skills or [])[:2],
            summary_reason="Complete your profile to compute full match alignment.",
        )
    else:
        match = compute_match_score(profile, job, user=current_user)

    res = await generate_referrer_endorsement_pitch(
        candidate_name=current_user.full_name,
        profile=profile,
        job=job,
        company=company,
        match=match,
        regenerate=payload.regenerate,
        previous_pitch=payload.previous_pitch,
    )
    return GeneratePitchResponse(
        job_id=job.id,
        endorsement_pitch=res.endorsement_pitch,
        matched_skills=res.matched_skills,
        missing_keywords=res.missing_keywords,
        source=res.source,
        generated_via=res.generated_via,
    )


@router.post("/custom-job-preview", response_model=MatchPreviewOut)
async def create_or_link_custom_job_preview(
    payload: CustomJobPreviewRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MatchPreviewOut:
    """Validate a candidate-submitted job link + ID, link or persist the Job, and score match."""
    profile = _require_completed_profile(current_user)

    company: Company | None = None
    if payload.company_id is not None:
        company = (
            await db.execute(select(Company).where(Company.id == payload.company_id))
        ).scalar_one_or_none()
    elif payload.company_slug:
        slug_clean = payload.company_slug.strip().lower()
        company = (
            await db.execute(select(Company).where(Company.slug == slug_clean))
        ).scalar_one_or_none()
        if company is None and slug_clean in COMPANIES_BY_SLUG:
            company = await ensure_company(db, COMPANIES_BY_SLUG[slug_clean].name)
        elif company is None and payload.company_name and payload.company_name.strip():
            company = await ensure_company(db, payload.company_name.strip())
    elif payload.company_name and payload.company_name.strip():
        company = await ensure_company(db, payload.company_name.strip())

    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected company was not found in ReferHub.",
        )

    cleaned_url = validate_company_career_url(
        str(payload.apply_url),
        company.slug,
        company.name,
    )
    ext_job_id = payload.external_job_id.strip()

    existing_job = (
        await db.execute(
            select(Job).where(
                Job.company_id == company.id,
                func.lower(Job.external_job_id) == ext_job_id.lower(),
            )
        )
    ).scalar_one_or_none()

    if existing_job is not None:
        _ensure_not_walkin_job(existing_job)
        job, _created = await normalize_and_upsert_job(
            db,
            RawJobPosting(
                external_job_id=existing_job.external_job_id,
                company_name=company.name,
                title=existing_job.title,
                description=existing_job.description,
                locations=list(existing_job.locations or [payload.location.strip() or "India"]),
                workplace_type=(
                    existing_job.workplace_type
                    if existing_job.workplace_type in ("On-site", "Hybrid", "Remote", "Not Specified")
                    else "Not Specified"
                ),
                raw_experience_text=existing_job.experience_label,
                skills_hint=list(existing_job.skills or []),
                apply_url=existing_job.apply_url or cleaned_url,
                posted_at=existing_job.posted_at.isoformat() if existing_job.posted_at else None,
            ),
            company=company,
            source_type=existing_job.source_type,
            submitted_by_user_id=existing_job.submitted_by_user_id or current_user.id,
        )
    else:
        meta = await inspect_career_url(
            cleaned_url,
            company_slug=company.slug,
            company_name=company.name,
        )
        title = payload.job_title.strip() or (meta.suggested_title or "Software Engineer")
        raw_loc = payload.location.strip() or meta.suggested_location or "India"
        loc_list = [f"{raw_loc}, India" if "india" not in raw_loc.lower() else raw_loc]
        job, _created = await normalize_and_upsert_job(
            db,
            RawJobPosting(
                external_job_id=ext_job_id,
                company_name=company.name,
                title=title,
                description=None,
                locations=loc_list,
                workplace_type="Not Specified",
                skills_hint=list(meta.detected_skills or []),
                apply_url=cleaned_url,
                posted_at=None,
            ),
            company=company,
            source_type="candidate_submitted",
            submitted_by_user_id=current_user.id,
        )

    return await _build_match_preview(db, profile, job, company, user=current_user)


@router.post("/generate-pitch", response_model=GeneratePitchResponse)
async def generate_referral_endorsement_pitch(
    payload: GeneratePitchRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> GeneratePitchResponse:
    """Generate a 2-3 sentence 3rd-person ATS endorsement pitch + top matched/missing keywords."""
    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == payload.job_id, Job.is_active.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active job not found")
    job, company = row
    _ensure_not_walkin_job(job)

    profile = current_user.candidate_profile
    if profile is None:
        from app.services.match_scorer import MatchScoreResult

        match = MatchScoreResult(
            match_score=0,
            matched_skills=[],
            missing_skills=list(job.skills or [])[:2],
            summary_reason="Complete your profile to compute full match alignment.",
        )
    else:
        match = compute_match_score(profile, job, user=current_user)

    res = await generate_referrer_endorsement_pitch(
        candidate_name=current_user.full_name,
        profile=profile,
        job=job,
        company=company,
        match=match,
        regenerate=payload.regenerate,
        previous_pitch=payload.previous_pitch,
    )
    return GeneratePitchResponse(
        job_id=job.id,
        endorsement_pitch=res.endorsement_pitch,
        matched_skills=res.matched_skills,
        missing_keywords=res.missing_keywords,
        source=res.source,
        generated_via=res.generated_via,
    )


async def _ensure_no_duplicate_active_request(
    db: AsyncSession,
    *,
    candidate_id: UUID,
    company_id: UUID,
    external_job_id: str,
) -> None:
    """Prevent duplicate active referrals for the same candidate + (company_id, external_job_id)."""
    active_dup = (
        await db.execute(
            select(ReferralRequest.id)
            .join(Job, ReferralRequest.job_id == Job.id)
            .where(
                ReferralRequest.candidate_id == candidate_id,
                ReferralRequest.status.in_(
                    ["open_for_referrers", "claimed_in_progress", "referral_submitted"]
                ),
                Job.company_id == company_id,
                func.lower(Job.external_job_id) == external_job_id.strip().lower(),
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if active_dup is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You already have an active referral request for this role.",
        )


@router.post("/create-order", response_model=CreateOrderResponse, status_code=status.HTTP_201_CREATED)
async def create_referral_order(
    payload: CreateOrderRequest,
    current_user: User = Depends(require_non_admin_user),
    db: AsyncSession = Depends(get_db),
) -> CreateOrderResponse:
    """Create a pending referral request + escrow payment order (Razorpay or dev_sandbox)."""
    profile = _require_completed_profile(current_user)

    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == payload.job_id, Job.is_active.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active job not found")
    job, company = row
    _ensure_not_walkin_job(job)

    # Prevent duplicate active request for same candidate + (company_id, external_job_id)
    await _ensure_no_duplicate_active_request(
        db,
        candidate_id=current_user.id,
        company_id=company.id,
        external_job_id=job.external_job_id,
    )

    # Cancel any stale unpaid pending_payment requests for this same job
    await db.execute(
        update(ReferralRequest)
        .where(
            ReferralRequest.candidate_id == current_user.id,
            ReferralRequest.job_id == job.id,
            ReferralRequest.status == "pending_payment",
        )
        .values(status="cancelled")
    )

    match = compute_match_score(profile, job)
    from app.services.pro_service import tier_pricing

    tier_fee, _ = tier_pricing(getattr(company, "tier", "standard"))
    fee_inr = int(getattr(company, "referral_fee_inr", None) or tier_fee)
    snap_path, snap_text = _resolve_user_resume_snapshot(
        current_user, profile, payload.resume_url
    )

    # If candidate attached a tailored JobResume, render & snapshot THAT exact template PDF (e.g. Modern Tech)
    attached_jr_id: UUID | None = None
    if payload.job_resume_id:
        from app.db.models import JobResume
        from app.services.pro_service import generate_ats_pdf_bytes

        jr = (
            await db.execute(
                select(JobResume).where(
                    JobResume.id == payload.job_resume_id,
                    JobResume.user_id == current_user.id,
                )
            )
        ).scalar_one_or_none()
        if jr is not None:
            attached_jr_id = jr.id
            try:
                tpl = (jr.template_id or "classic").strip().lower()
                if tpl not in ("classic", "modern", "executive", "market"):
                    tpl = "classic"
                pdf_bytes = generate_ats_pdf_bytes(
                    current_user,
                    job,
                    company.name,
                    jr.tailored_sections or {},
                    template_id=tpl,
                    highlight_additions=False,
                )
                RESUMES_DIR.mkdir(parents=True, exist_ok=True)
                tailored_filename = f"{current_user.id}_tailored_{jr.id.hex[:10]}_{tpl}.pdf"
                tailored_path = RESUMES_DIR / tailored_filename
                tailored_path.write_bytes(pdf_bytes)
                snap_path = str(tailored_path)
                secs = jr.tailored_sections or {}
                snap_text = "\n".join(
                    [
                        str(secs.get("summary") or ""),
                        ", ".join(str(s) for s in (secs.get("skills_flat") or [])),
                        "\n".join(str(b) for b in (secs.get("experience_bullets") or [])),
                    ]
                ).strip() or snap_text
            except Exception:
                pass

    ref_req = ReferralRequest(
        job_id=job.id,
        company_id=company.id,
        candidate_id=current_user.id,
        status="pending_payment",
        candidate_pitch=payload.candidate_pitch.strip(),
        endorsement_pitch=(payload.endorsement_pitch or payload.candidate_pitch).strip(),
        match_score=match.match_score,
        matched_skills=match.matched_skills,
        missing_skills=match.missing_skills,
        resume_file_path=snap_path,
        resume_extracted_text=snap_text,
        job_resume_id=attached_jr_id,
        fee_amount_inr=fee_inr,
    )
    db.add(ref_req)
    await db.flush()

    if settings.razorpay_enabled:
        gateway = "razorpay"
        async with httpx.AsyncClient(timeout=10.0) as client:
            rzp_resp = await client.post(
                "https://api.razorpay.com/v1/orders",
                auth=(settings.razorpay_key_id or "", settings.razorpay_key_secret or ""),
                json={
                    "amount": fee_inr * 100,
                    "currency": "INR",
                    "receipt": f"referhub_{ref_req.id.hex[:16]}",
                    "notes": {
                        "platform": "ReferHub",
                        "description": "ReferHub Verified Referral Escrow",
                        "company": company.name,
                    },
                },
            )
            if rzp_resp.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Failed to initialize Razorpay test order",
                )
            gateway_order_id = str(rzp_resp.json()["id"])
    else:
        gateway = "dev_sandbox"
        gateway_order_id = f"order_sandbox_{uuid.uuid4().hex[:14]}"

    payment = PaymentTransaction(
        referral_request_id=ref_req.id,
        candidate_id=current_user.id,
        gateway=gateway,
        gateway_order_id=gateway_order_id,
        amount_inr=fee_inr,
        currency="INR",
        escrow_status="created",
    )
    db.add(payment)
    await db.commit()

    return CreateOrderResponse(
        referral_request_id=ref_req.id,
        payment_transaction_id=payment.id,
        gateway=gateway,  # type: ignore[arg-type]
        gateway_order_id=gateway_order_id,
        razorpay_key_id=settings.razorpay_key_id if gateway == "razorpay" else None,
        amount_inr=fee_inr,
        currency="INR",
        job_title=job.title,
        company_name=company.name,
    )


async def _activate_escrow_and_broadcast(
    db: AsyncSession,
    req: ReferralRequest,
    payment: PaymentTransaction,
) -> ReferralRequestOut:
    """Transition request to open_for_referrers, set 24h SLA, and broadcast to referrers."""
    now = datetime.now(timezone.utc)
    payment.escrow_status = "held_in_escrow"
    req.status = "open_for_referrers"
    req.expires_at = now + timedelta(hours=24)

    await db.commit()

    ref_rows = (
        await db.execute(
            select(ReferrerVerification.user_id, ReferrerVerification.work_email).where(
                ReferrerVerification.company_id == req.company_id,
                ReferrerVerification.verification_status == "approved",
                ReferrerVerification.user_id != req.candidate_id,
            )
        )
    ).all()
    for ref_uid, _ref_email in ref_rows:
        db.add(
            UserNotification(
                user_id=ref_uid,
                title=f"New Referral Request: {req.company.name}",
                message=(
                    f"{req.match_score}% match candidate requested a referral for "
                    f"'{req.job.title}'. Claim and submit proof within 4 hours."
                ),
                link_url="/referrer/inbox",
            )
        )
    if ref_rows:
        await db.commit()
    logger.warning(
        "[ReferHub Broadcast] (%s) New %d%% match referral request %s for %s (%s). Notified %d approved referrers: %s",
        payment.gateway,
        req.match_score,
        req.id,
        req.job.title,
        req.company.name,
        len(ref_rows),
        [r[1] for r in ref_rows],
    )

    refreshed = await _load_full_referral(db, req.id)
    return _serialize_referral(refreshed, include_referrer=True)


@router.post("/confirm-payment", response_model=ReferralRequestOut)
async def confirm_referral_payment(
    payload: ConfirmPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Confirm Razorpay/Sandbox escrow payment, open 24h SLA window, and broadcast."""
    req = await _load_full_referral(db, payload.referral_request_id)
    _ensure_not_walkin_job(req.job)
    if req.candidate_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this referral request",
        )

    payment = req.payment_transaction
    if payment is None or payment.gateway_order_id != payload.gateway_order_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Payment order mismatch",
        )

    if req.status != "pending_payment":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Referral request is already in '{req.status}' state",
        )
    await _ensure_no_duplicate_active_request(
        db,
        candidate_id=current_user.id,
        company_id=req.company_id,
        external_job_id=req.job.external_job_id,
    )

    if payload.simulate_failure:
        payment.escrow_status = "failed"
        req.status = "cancelled"
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Payment failed in sandbox simulation. Request was cancelled without broadcast.",
        )

    if payment.gateway == "razorpay":
        if not payload.gateway_payment_id or not payload.gateway_signature:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing Razorpay payment_id or signature",
            )
        expected_sig = hmac.new(
            (settings.razorpay_key_secret or "").encode("utf-8"),
            f"{payload.gateway_order_id}|{payload.gateway_payment_id}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected_sig, payload.gateway_signature):
            payment.escrow_status = "failed"
            await db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Razorpay payment signature",
            )
        payment.gateway_payment_id = payload.gateway_payment_id
        payment.gateway_signature = payload.gateway_signature
    else:
        payment.gateway_payment_id = payload.gateway_payment_id or f"pay_sandbox_{uuid.uuid4().hex[:14]}"
        payment.gateway_signature = payload.gateway_signature or "sig_sandbox_verified"

    return await _activate_escrow_and_broadcast(db, req, payment)


@router.post("/confirm-apple-iap", response_model=ReferralRequestOut)
async def confirm_apple_iap_payment(
    payload: ConfirmAppleIapRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Verify Apple StoreKit 2 IAP receipt, hold escrow, and broadcast to company referrers."""
    req = await _load_full_referral(db, payload.referral_request_id)
    _ensure_not_walkin_job(req.job)
    if req.candidate_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not own this referral request",
        )

    if req.status != "pending_payment":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Referral request is already in '{req.status}' state",
        )
    await _ensure_no_duplicate_active_request(
        db,
        candidate_id=current_user.id,
        company_id=req.company_id,
        external_job_id=req.job.external_job_id,
    )

    verified = await verify_storekit2_transaction(
        product_id=payload.product_id,
        transaction_id=payload.transaction_id,
        jws_representation=payload.jws_representation,
    )

    dup_tx = (
        await db.execute(
            select(PaymentTransaction).where(
                PaymentTransaction.apple_transaction_id == verified.transaction_id,
                PaymentTransaction.referral_request_id != req.id,
            )
        )
    ).scalar_one_or_none()
    if dup_tx is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Apple StoreKit transaction ID has already been redeemed.",
        )

    payment = req.payment_transaction
    if payment is None:
        payment = PaymentTransaction(
            referral_request_id=req.id,
            candidate_id=current_user.id,
            gateway="apple_iap",
            gateway_order_id=f"apple_{verified.transaction_id}",
            amount_inr=req.fee_amount_inr,
            currency="INR",
            escrow_status="created",
        )
        db.add(payment)

    payment.gateway = "apple_iap"
    payment.apple_transaction_id = verified.transaction_id
    payment.apple_product_id = verified.product_id
    payment.apple_jws_payload = verified.jws_payload
    payment.gateway_payment_id = f"iap_{verified.verified_via}_{verified.transaction_id}"

    return await _activate_escrow_and_broadcast(db, req, payment)


@router.post("/pay-with-wallet", response_model=ReferralRequestOut)
async def pay_with_wallet_credits(
    payload: PayWithWalletRequest,
    current_user: User = Depends(require_non_admin_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Redeem ReferHub wallet_credits_inr for an existing pending order or new job request."""
    profile = _require_completed_profile(current_user)
    req: ReferralRequest

    if payload.referral_request_id is not None:
        req = await _load_full_referral(db, payload.referral_request_id)
        _ensure_not_walkin_job(req.job)
        if req.candidate_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not own this referral request",
            )
        if req.status != "pending_payment":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Referral request is already in '{req.status}' state",
            )
        if payload.resume_url:
            snap_path, snap_text = _resolve_user_resume_snapshot(
                current_user, profile, payload.resume_url
            )
            req.resume_file_path = snap_path
            req.resume_extracted_text = snap_text
    else:
        if payload.job_id is None or not payload.candidate_pitch:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide referral_request_id or (job_id + candidate_pitch)",
            )
        order_resp = await create_referral_order(
            CreateOrderRequest(
                job_id=payload.job_id,
                candidate_pitch=payload.candidate_pitch,
                endorsement_pitch=payload.endorsement_pitch,
                resume_url=payload.resume_url,
                job_resume_id=payload.job_resume_id,
            ),
            current_user=current_user,
            db=db,
        )
        req = await _load_full_referral(db, order_resp.referral_request_id)

    # Refresh candidate row with lock / fresh value
    user_row = (
        await db.execute(select(User).where(User.id == current_user.id).with_for_update())
    ).scalar_one()

    if user_row.wallet_credits_inr < req.fee_amount_inr:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Insufficient ReferHub Wallet balance (₹{user_row.wallet_credits_inr} available, "
                f"₹{req.fee_amount_inr} required)."
            ),
        )

    user_row.wallet_credits_inr -= req.fee_amount_inr
    payment = req.payment_transaction
    if payment is None:
        payment = PaymentTransaction(
            referral_request_id=req.id,
            candidate_id=current_user.id,
            gateway="wallet_credit",
            gateway_order_id=f"order_wallet_{uuid.uuid4().hex[:14]}",
            amount_inr=req.fee_amount_inr,
            currency="INR",
            escrow_status="created",
        )
        db.add(payment)

    payment.gateway = "wallet_credit"
    payment.gateway_payment_id = f"pay_wallet_{uuid.uuid4().hex[:14]}"
    payment.gateway_signature = "wallet_credit_verified"

    _ = profile
    return await _activate_escrow_and_broadcast(db, req, payment)


@router.get("/my-requests", response_model=list[ReferralRequestOut])
async def list_my_referral_requests(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReferralRequestOut]:
    """List candidate's own referral requests with live SLA countdown and escrow status."""
    await process_expired_sla_requests(db)

    stmt = (
        select(ReferralRequest)
        .options(
            selectinload(ReferralRequest.job),
            selectinload(ReferralRequest.company),
            selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralRequest.proof),
            selectinload(ReferralRequest.claimed_by_referrer).selectinload(User.referrer_verification),
        )
        .where(
            ReferralRequest.candidate_id == current_user.id,
            ReferralRequest.status != "cancelled",
        )
        .order_by(ReferralRequest.created_at.desc())
    )
    rows = (await db.execute(stmt)).scalars().all()
    return [_serialize_referral(req, include_referrer=True) for req in rows]


@router.get("/referrer-inbox", response_model=list[ReferralRequestOut])
async def list_referrer_inbox(
    sort_by: str = Query(default="match_desc"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReferralRequestOut]:
    """Return open company broadcast requests + requests claimed by the approved referrer."""
    verif = _require_approved_referrer(current_user)
    await process_expired_sla_requests(db)

    order_clauses = (
        (ReferralRequest.expires_at.asc().nulls_last(), ReferralRequest.match_score.desc())
        if sort_by == "expiring_soon"
        else (ReferralRequest.match_score.desc(), ReferralRequest.expires_at.asc().nulls_last())
    )

    stmt = (
        select(ReferralRequest)
        .options(
            selectinload(ReferralRequest.job),
            selectinload(ReferralRequest.company),
            selectinload(ReferralRequest.payment_transaction),
            selectinload(ReferralRequest.proof),
            selectinload(ReferralRequest.candidate).selectinload(User.candidate_profile),
            selectinload(ReferralRequest.claimed_by_referrer).selectinload(User.referrer_verification),
        )
        .where(
            ReferralRequest.company_id == verif.company_id,
            ReferralRequest.candidate_id != current_user.id,
            (
                (ReferralRequest.status == "open_for_referrers")
                | (
                    (ReferralRequest.claimed_by_referrer_id == current_user.id)
                    & (ReferralRequest.status.in_(["claimed_in_progress", "referral_submitted", "expired_refunded"]))
                )
            ),
        )
        .order_by(*order_clauses)
    )
    rows = (await db.execute(stmt)).scalars().all()
    attached_ids = [r.job_resume_id for r in rows if r.job_resume_id is not None]
    verified_ids: set[UUID] = set()
    if attached_ids:
        from app.db.models import JobResume
        vr = (
            await db.execute(
                select(JobResume.id).where(
                    JobResume.id.in_(attached_ids),
                    JobResume.tailored_score >= 90,
                )
            )
        ).scalars().all()
        verified_ids = set(vr)
    for r in rows:
        setattr(r, "_ats_verified", bool(r.job_resume_id and r.job_resume_id in verified_ids))
    return [_serialize_referral(req, include_candidate=True, include_referrer=True) for req in rows]


@router.post("/{request_id}/claim", response_model=ReferralRequestOut)
async def claim_referral_request(
    request_id: UUID,
    current_user: User = Depends(require_non_admin_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Atomically claim an open referral request for the verified referrer's company."""
    verif = _require_approved_referrer(current_user)
    await process_expired_sla_requests(db)

    # Prevent claiming own referral request (HTTP 400) before atomic claim lock
    owner_row = (
        await db.execute(
            select(ReferralRequest.candidate_id).where(ReferralRequest.id == request_id)
        )
    ).first()
    if owner_row is not None and owner_row.candidate_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot claim your own referral request.",
        )

    now = datetime.now(timezone.utc)
    claim_stmt = (
        update(ReferralRequest)
        .where(
            ReferralRequest.id == request_id,
            ReferralRequest.company_id == verif.company_id,
            ReferralRequest.candidate_id != current_user.id,
            ReferralRequest.status == "open_for_referrers",
            ReferralRequest.claimed_by_referrer_id.is_(None),
            or_(ReferralRequest.expires_at.is_(None), ReferralRequest.expires_at > now),
        )
        .values(
            status="claimed_in_progress",
            claimed_by_referrer_id=current_user.id,
            claimed_at=now,
        )
        .returning(ReferralRequest.id)
    )
    claimed_id = (await db.execute(claim_stmt)).scalar_one_or_none()
    if claimed_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This request was just claimed by another referrer.",
        )

    await db.commit()
    refreshed = await _load_full_referral(db, request_id)
    db.add(
        UserNotification(
            user_id=refreshed.candidate_id,
            title=f"Referrer Claimed: {refreshed.company.name}",
            message=(
                f"A verified {refreshed.company.name} employee claimed your request for "
                f"'{refreshed.job.title}'. Proof is expected within 4 hours."
            ),
            link_url="/my-referrals",
        )
    )
    await db.commit()
    return _serialize_referral(refreshed, include_candidate=True, include_referrer=True)


@router.post("/{request_id}/dev-simulate-expire", response_model=ReferralRequestOut)
async def dev_simulate_sla_expire(
    request_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferralRequestOut:
    """Local dev helper: fast-forward a request past 24h SLA and trigger auto-refund."""
    if settings.env.lower() != "development" and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="SLA expiry simulation is only available in development mode",
        )

    req = await _load_full_referral(db, request_id)
    if req.candidate_id != current_user.id and not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    if req.status not in ("open_for_referrers", "claimed_in_progress"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot expire request in '{req.status}' state",
        )

    req.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    await db.commit()
    await process_expired_sla_requests(db)

    refreshed = await _load_full_referral(db, request_id)
    return _serialize_referral(refreshed, include_referrer=True)
