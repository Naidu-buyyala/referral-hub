import json
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_admin_user
from app.config.companies_registry import (
    REGISTRY_JSON_PATH,
    CompanyConfig,
    load_companies_registry,
)
from app.core.config import get_settings
from app.core.security import get_current_user, hash_password, verify_password
from app.db.models import Company, ReferrerInvite, ReferrerVerification, User, UserNotification
from app.db.repository import ensure_company
from app.db.session import get_db
from app.fetchers.orchestrator import orchestrator
from app.schemas.auth import (
    AdminApproveResponse,
    ReferrerVerificationOut,
    SendOtpRequest,
    SendOtpResponse,
    VerifyOtpRequest,
)
from app.services.profile_service import serialize_verification
from app.services.waitlist_service import notify_company_waitlist

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/api/v1/referrer", tags=["referrer"])


class SupportedCompanyOut(BaseModel):
    name: str
    slug: str
    allowed_email_domains: list[str]
    brand_color: str
    logo_url: str
    career_portal_url: str
    verified_referrers_count: int = 0


FREE_EMAIL_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "yahoo.co.in",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "proton.me",
    "protonmail.com",
    "aol.com",
    "rediffmail.com",
    "zoho.com",
}


def _validate_basic_corporate_email(work_email: str) -> tuple[str, str]:
    cleaned = work_email.strip().lower()
    if "@" not in cleaned or cleaned.count("@") != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid corporate work email address.",
        )

    local_part, domain = cleaned.split("@", 1)
    if not local_part or "." not in domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid corporate work email address.",
        )

    if domain in FREE_EMAIL_DOMAINS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Free email domains ({domain}) are rejected. Use your official company email.",
        )
    return cleaned, domain


def _slugify_company(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "custom-company"


def _resolve_or_register_company_for_otp(
    *,
    company_slug: str,
    work_email: str,
    custom_company_name: str | None,
    careers_url: str | None,
) -> tuple[str, CompanyConfig, bool]:
    cleaned_email, domain = _validate_basic_corporate_email(work_email)
    all_configs = load_companies_registry(scope="all_india", include_inactive=True)
    by_slug = {c.slug: c for c in all_configs}
    slug = company_slug.strip().lower()

    if slug != "other":
        cfg = by_slug.get(slug)
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported company '{company_slug}'. Select a listed company or choose Other.",
            )
        if cfg.allowed_email_domains and domain not in cfg.allowed_email_domains:
            expected = ", ".join(f"@{d}" for d in cfg.allowed_email_domains)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Work email domain '@{domain}' does not match {cfg.name} ({expected}).",
            )
        return cleaned_email, cfg, False

    # "Other" company onboarding: match existing domain first, otherwise append to companies_registry.json
    clean_name = (custom_company_name or "").strip()
    if len(clean_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter your company name when selecting Other.",
        )

    for existing_cfg in all_configs:
        if domain in existing_cfg.allowed_email_domains:
            return cleaned_email, existing_cfg, False

    target_slug = _slugify_company(clean_name)
    if target_slug in by_slug:
        existing_cfg = by_slug[target_slug]
        if existing_cfg.allowed_email_domains and domain not in existing_cfg.allowed_email_domains:
            expected = ", ".join(f"@{d}" for d in existing_cfg.allowed_email_domains)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"'{existing_cfg.name}' already exists with domain {expected}.",
            )
        return cleaned_email, existing_cfg, False

    clean_careers = (careers_url or "").strip()
    if clean_careers and not clean_careers.startswith(("http://", "https://")):
        clean_careers = f"https://{clean_careers}"
    if not clean_careers:
        clean_careers = f"https://www.{domain}/careers"

    raw_items: list[dict] = json.loads(REGISTRY_JSON_PATH.read_text(encoding="utf-8"))
    new_entry = {
        "slug": target_slug,
        "name": clean_name,
        "tier": "all_india",
        "ats_type": "ai_scout",
        "ats_board_token": None,
        "careers_url": clean_careers,
        "corporate_domains": [domain],
        "active": True,
        "brand_color": "#4F46E5",
        "logo_domain": domain,
    }
    raw_items.append(new_entry)
    REGISTRY_JSON_PATH.write_text(json.dumps(raw_items, indent=2) + "\n", encoding="utf-8")
    refreshed_configs = orchestrator.refresh_registry()
    created_cfg = next(c for c in refreshed_configs if c.slug == target_slug)
    return cleaned_email, created_cfg, True


@router.get("/companies", response_model=list[SupportedCompanyOut])
async def list_supported_companies(
    db: AsyncSession = Depends(get_db),
) -> list[SupportedCompanyOut]:
    """Return all supported companies, accepted domains, and active referrer counts."""
    ref_rows = (
        await db.execute(
            select(Company.slug, func.count(ReferrerVerification.id))
            .join(
                ReferrerVerification,
                (ReferrerVerification.company_id == Company.id)
                & (ReferrerVerification.verification_status == "approved"),
                isouter=True,
            )
            .group_by(Company.slug)
        )
    ).all()
    counts_by_slug = {slug: int(cnt or 0) for slug, cnt in ref_rows}
    all_configs = load_companies_registry(scope="all_india", include_inactive=False)

    return [
        SupportedCompanyOut(
            name=cfg.name,
            slug=cfg.slug,
            allowed_email_domains=list(cfg.allowed_email_domains),
            brand_color=cfg.brand_color,
            logo_url=cfg.logo_url,
            career_portal_url=cfg.career_portal_url,
            verified_referrers_count=counts_by_slug.get(cfg.slug, 0),
        )
        for cfg in all_configs
    ]


@router.get("/me", response_model=ReferrerVerificationOut | None)
async def get_my_referrer_verification(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferrerVerificationOut | None:
    """Return the authenticated user's corporate referrer verification status."""
    stmt = (
        select(ReferrerVerification)
        .options(selectinload(ReferrerVerification.company))
        .where(ReferrerVerification.user_id == current_user.id)
    )
    verif = (await db.execute(stmt)).scalar_one_or_none()
    return serialize_verification(verif) if verif else None


@router.post("/send-otp", response_model=SendOtpResponse)
async def send_work_email_otp(
    payload: SendOtpRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SendOtpResponse:
    """Validate corporate domain, store hashed 6-digit OTP (10m expiry), and send/preview."""
    cleaned_email, target_cfg, newly_added = _resolve_or_register_company_for_otp(
        company_slug=payload.company_slug,
        work_email=payload.work_email,
        custom_company_name=payload.custom_company_name,
        careers_url=payload.careers_url,
    )
    slug = target_cfg.slug

    # Ensure no other user has claimed this exact corporate work email
    conflict = (
        await db.execute(
            select(ReferrerVerification).where(
                ReferrerVerification.work_email == cleaned_email,
                ReferrerVerification.user_id != current_user.id,
            )
        )
    ).scalar_one_or_none()
    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This corporate work email is already registered by another user.",
        )

    company = (
        await db.execute(select(Company).where(Company.slug == slug))
    ).scalar_one_or_none()
    if company is None:
        company = await ensure_company(db, target_cfg.name)

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    otp_hash = hash_password(otp_code)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    verif = (
        await db.execute(
            select(ReferrerVerification).where(ReferrerVerification.user_id == current_user.id)
        )
    ).scalar_one_or_none()

    if verif is None:
        verif = ReferrerVerification(
            user_id=current_user.id,
            company_id=company.id,
            work_email=cleaned_email,
            work_email_verified=False,
            otp_code_hash=otp_hash,
            otp_expires_at=expires_at,
            department_or_title=(
                payload.department_or_title.strip() if payload.department_or_title else None
            ),
            employee_tenure_years=payload.employee_tenure_years,
            verification_status="unverified",
            verified_at=None,
        )
        db.add(verif)
    else:
        verif.company_id = company.id
        verif.work_email = cleaned_email
        verif.work_email_verified = False
        verif.otp_code_hash = otp_hash
        verif.otp_expires_at = expires_at
        verif.department_or_title = (
            payload.department_or_title.strip() if payload.department_or_title else None
        )
        verif.employee_tenure_years = payload.employee_tenure_years
        verif.verification_status = "unverified"
        verif.verified_at = None

    await db.commit()

    refreshed = (
        await db.execute(
            select(ReferrerVerification)
            .options(selectinload(ReferrerVerification.company))
            .where(ReferrerVerification.id == verif.id)
        )
    ).scalar_one()

    is_dev = settings.env.lower() == "development"
    logger.warning(
        "[ReferHub OTP] Your ReferHub Corporate Verification Code for %s: %s",
        cleaned_email,
        otp_code,
    )

    prefix_note = (
        f"Added {target_cfg.name} (@{cleaned_email.split('@', 1)[1]}) to ReferHub! "
        if newly_added
        else ""
    )
    return SendOtpResponse(
        message=f"{prefix_note}Your ReferHub Corporate Verification Code (6-digit OTP) was sent to {cleaned_email} (valid for 10 minutes).",
        verification=serialize_verification(refreshed),
        expires_in_minutes=10,
        dev_otp_preview=otp_code if is_dev else None,
    )


@router.post("/verify-otp", response_model=ReferrerVerificationOut)
async def verify_work_email_otp(
    payload: VerifyOtpRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReferrerVerificationOut:
    """Validate 6-digit corporate OTP and move status to `otp_verified_pending_admin`."""
    stmt = (
        select(ReferrerVerification)
        .options(selectinload(ReferrerVerification.company))
        .where(ReferrerVerification.user_id == current_user.id)
    )
    verif = (await db.execute(stmt)).scalar_one_or_none()
    if verif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending OTP verification found. Request an OTP first.",
        )

    if verif.otp_expires_at is None or verif.otp_expires_at < datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP has expired. Please request a new 6-digit code.",
        )

    if not verify_password(payload.otp_code.strip(), verif.otp_code_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 6-digit OTP code.",
        )

    verif.work_email_verified = True
    verif.otp_code_hash = None
    verif.otp_expires_at = None
    verif.verification_status = "otp_verified_pending_admin"

    if current_user.role_mode == "candidate":
        current_user.role_mode = "both"

    if payload.invite_ref and payload.invite_ref.strip():
        ref_val = payload.invite_ref.strip()
        invite_stmt = select(ReferrerInvite).where(
            ReferrerInvite.company_id == verif.company_id,
            ReferrerInvite.accepted_by_user_id.is_(None),
        )
        try:
            ref_uuid = UUID(ref_val)
            invite_stmt = invite_stmt.where(
                (ReferrerInvite.inviter_user_id == ref_uuid)
                | (ReferrerInvite.invite_code == ref_val)
            )
        except ValueError:
            invite_stmt = invite_stmt.where(ReferrerInvite.invite_code == ref_val)
        invite_row = (await db.execute(invite_stmt.limit(1))).scalar_one_or_none()
        if invite_row is not None:
            invite_row.accepted_by_user_id = current_user.id
            invite_row.accepted_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(verif)
    return serialize_verification(verif)


@router.post("/admin/approve/{verification_id}", response_model=AdminApproveResponse)
async def approve_referrer_verification(
    verification_id: UUID,
    _admin: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
) -> AdminApproveResponse:
    """Approve an OTP-verified referrer so they become active for their company."""

    stmt = (
        select(ReferrerVerification)
        .options(selectinload(ReferrerVerification.company))
        .where(ReferrerVerification.id == verification_id)
    )
    verif = (await db.execute(stmt)).scalar_one_or_none()
    if verif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Referrer verification record not found",
        )

    if not verif.work_email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Work email OTP must be verified before admin approval",
        )

    verif.verification_status = "approved"
    verif.verified_at = datetime.now(timezone.utc)
    db.add(
        UserNotification(
            user_id=verif.user_id,
            title=f"Verified Referrer Approved: {verif.company.name}",
            message=(
                f"You are now a verified {verif.company.name} referrer. "
                f"Open your Referrer Inbox to claim matching candidate requests."
            ),
            link_url="/referrer/inbox",
        )
    )
    notified_cnt = await notify_company_waitlist(db, verif.company)
    await db.commit()
    await db.refresh(verif)

    suffix = f" ({notified_cnt} waitlisted candidates notified)" if notified_cnt > 0 else ""
    return AdminApproveResponse(
        message=f"{verif.work_email} is now an Approved Verified Referrer for {verif.company.name}.{suffix}",
        verification=serialize_verification(verif),
    )
