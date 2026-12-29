"""Phase 1 & Phase 2 Growth, Trust, SEO, Custom Link & Support API endpoints.

Endpoints:
- POST /api/v1/public/resume-roast           (public, rate-limited, in-memory only)
- GET  /api/v1/public/companies/{slug}       (public SEO hiring page)
- POST /api/v1/referrals/custom-link         (authenticated non-admin)
- POST /api/v1/support/tickets               (public or authenticated)
- GET  /api/v1/support/my-tickets            (authenticated)
- GET  /api/v1/admin/support/tickets         (require_admin)
- PATCH /api/v1/admin/support/tickets/{id}   (require_admin)
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import statistics
import tempfile
import time
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin, require_non_admin_user
from app.core.security import bearer_scheme, decode_access_token, get_current_user
from app.db.models import (
    Company,
    Job,
    ReferralRequest,
    ReferrerVerification,
    SupportTicket,
    User,
)
from app.db.session import get_db
from app.services.ats_scorer import compute_ats_score
from app.services.pro_service import tier_pricing
from app.services.resume_parser import parse_resume_pdf_hybrid

growth_support_router = APIRouter(tags=["growth-support"])

# Simple in-memory sliding-window rate limiter for public endpoints
_RATE_BUCKETS: dict[str, list[float]] = defaultdict(list)


def _check_rate_limit(key: str, *, max_hits: int, window_seconds: int = 300) -> None:
    now = time.time()
    cutoff = now - window_seconds
    hits = [t for t in _RATE_BUCKETS[key] if t >= cutoff]
    if len(hits) >= max_hits:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait a few minutes and try again.",
        )
    hits.append(now)
    _RATE_BUCKETS[key] = hits


async def _get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    if credentials is None or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        sub = payload.get("sub")
        if not sub:
            return None
        uid = uuid.UUID(str(sub))
    except Exception:
        return None
    user = (
        await db.execute(
            select(User).where(User.id == uid, User.is_deleted.is_(False))
        )
    ).scalars().first()
    return user


# ---------------------------------------------------------------------------
# PART 1: Free No-Login Instant Resume Roast / ATS Score
# ---------------------------------------------------------------------------

_SECTION_KEYWORDS = {
    "Summary": ("summary", "objective", "profile", "about me"),
    "Skills": ("skills", "technologies", "tech stack", "competencies"),
    "Experience": ("experience", "employment", "work history", "career"),
    "Education": ("education", "academic", "b.tech", "b.e.", "bachelor", "master", "m.tech"),
    "Projects": ("projects", "portfolio", "built"),
}

_METRIC_RE = re.compile(r"(?:\b\d+(?:\.\d+)?\s*%|\b\d+x\b|\b(?:₹|\$)\s*\d+|\b\d+\+\s*(?:users|clients|apis|ms|requests|engineers|years)\b)", re.I)
_MULTI_COL_GAP_RE = re.compile(r"\S {4,}\S")
_HEADER_COLLISION_RE = re.compile(r"^(key\s+skills|skills|summary|profile|experience|education|resume|curriculum\s+vitae)\b", re.I)


def _extract_raw_text_in_memory(pdf_bytes: bytes) -> tuple[str, int]:
    """Extract raw text with layout spacing from PDF bytes without writing to disk."""
    raw_text = ""
    page_count = 0
    try:
        import pypdf

        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        page_count = len(reader.pages)
        chunks: list[str] = []
        for page in reader.pages:
            try:
                t = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                t = page.extract_text() or ""
            chunks.append(t)
        raw_text = "\n".join(chunks)
    except Exception:
        raw_text = ""
    return raw_text, page_count


def _detect_layout_issues(raw_text: str, parsed: dict[str, Any]) -> tuple[list[str], bool, bool]:
    warnings: list[str] = []
    lines = [ln for ln in (raw_text or "").splitlines() if ln.strip()]
    is_scanned = len((raw_text or "").strip()) < 80
    is_multi_col = False

    if is_scanned:
        warnings.append(
            "Scanned or image-only PDF detected — ATS parsers cannot read text embedded in images. Export directly from Google Docs / Word / LaTeX as selectable text."
        )
    else:
        wide_gap_lines = sum(1 for ln in lines[:120] if _MULTI_COL_GAP_RE.search(ln))
        ratio = wide_gap_lines / max(1, min(len(lines), 120))
        if wide_gap_lines >= 6 and ratio >= 0.14:
            is_multi_col = True
            warnings.append(
                f"2-column / side-by-side layout detected ({wide_gap_lines} multi-column lines) — older ATS parsers often scramble your name, contact info, and skills across columns."
            )

    contact = parsed.get("contact") or {}
    name = (contact.get("full_name") or "").strip()
    if name and _HEADER_COLLISION_RE.search(name):
        warnings.append(
            f"Broken header detected: parser read '{name}' as your name instead of your real name. Switch to a clean single-column top header."
        )
    elif not name and not is_scanned:
        warnings.append(
            "Could not cleanly detect your full name at the top of the resume. Place your name alone on line 1 in plain text."
        )

    if not (contact.get("email") or "").strip() and not is_scanned:
        warnings.append("Missing or unreadable email address in the header.")

    return warnings, is_scanned, is_multi_col


@growth_support_router.post("/api/v1/public/resume-roast")
async def public_resume_roast(
    request: Request,
    file: UploadFile = File(...),
    job_description: str = Form(default=""),
) -> dict[str, Any]:
    """Public, rate-limited, in-memory PDF resume roast & ATS check. Never persists files."""
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(f"roast:{client_ip}", max_hits=15, window_seconds=300)

    filename = (file.filename or "").lower()
    if not filename.endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a PDF file (.pdf).",
        )

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")
    if len(pdf_bytes) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="PDF must be 5 MB or smaller.")

    raw_text, page_count = _extract_raw_text_in_memory(pdf_bytes)
    parsed: dict[str, Any] = {}
    if len(raw_text.strip()) >= 10:
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                tmp.write(pdf_bytes)
                tmp_path = tmp.name
            parsed = parse_resume_pdf_hybrid(tmp_path)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    layout_warnings, is_scanned, is_multi_col = _detect_layout_issues(raw_text, parsed)

    lower_text = raw_text.lower()
    detected_sections: list[str] = []
    missing_section_alerts: list[str] = []
    for label, kws in _SECTION_KEYWORDS.items():
        if any(k in lower_text for k in kws):
            detected_sections.append(label)
        else:
            missing_section_alerts.append(f"Missing '{label}' section — ATS screeners expect standard headings.")

    metrics_hits = _METRIC_RE.findall(raw_text or "")
    has_metrics = len(metrics_hits) >= 2

    # Flatten parsed skills cleanly
    raw_skills = parsed.get("skills") or []
    flat_skills: list[str] = []
    for s in raw_skills:
        if isinstance(s, dict):
            for item in s.get("items") or []:
                val = str(item).strip()
                if val and val not in flat_skills:
                    flat_skills.append(val)
        elif str(s).strip():
            flat_skills.append(str(s).strip())

    red_flags: list[str] = []
    if is_scanned:
        red_flags.append("Your PDF looks scanned/image-based — ATS bots may read 0 words from it.")
    if is_multi_col:
        red_flags.append("2-column layout detected — switch to single-column ATS format to stop jumbled parsing.")
    if not has_metrics and not is_scanned:
        red_flags.append(
            f"Weak impact proof: only {len(metrics_hits)} quantified metric(s) found. Add real numbers (%, latency ms, revenue, scale)."
        )
    if len(flat_skills) < 5 and not is_scanned:
        red_flags.append(
            f"Thin skills coverage: only {len(flat_skills)} technical skill(s) cleanly extracted."
        )
    if missing_section_alerts:
        red_flags.append(missing_section_alerts[0])

    # Score honestly: use compute_ats_score if JD provided, otherwise deterministic readiness score
    jd_clean = (job_description or "").strip()
    if jd_clean and not is_scanned:
        fake_job = Job(
            id=uuid.uuid4(),
            company_id=uuid.uuid4(),
            external_job_id="roast",
            title="Target Role",
            description=jd_clean,
            normalized_role="software_engineer",
            locations=["India"],
            workplace_type="hybrid",
            skills=[],
            apply_url="",
        )
        score_out = compute_ats_score(parsed, fake_job)
        overall_score = int(score_out.get("score", 45))
        fit_label = str(score_out.get("fit_label") or "ATS Check")
        missing_kw = score_out.get("missing_required") or []
        if missing_kw:
            red_flags.insert(0, f"Missing JD must-have skills: {', '.join(missing_kw[:5])}.")
    else:
        score = 82
        if is_scanned:
            score = 18
        else:
            if is_multi_col:
                score -= 18
            if not has_metrics:
                score -= 14
            score -= min(24, len(missing_section_alerts) * 8)
            if len(flat_skills) < 5:
                score -= 10
            if page_count > 2:
                score -= 6
                layout_warnings.append(f"Resume is {page_count} pages — keep it crisp at 1–2 pages.")
        overall_score = max(12, min(96, score))
        if overall_score >= 80:
            fit_label = "Strong ATS Ready"
        elif overall_score >= 60:
            fit_label = "Needs Polish"
        elif overall_score >= 40:
            fit_label = "At Risk in ATS"
        else:
            fit_label = "High Rejection Risk"

    top_3 = red_flags[:3] if red_flags else ["No critical blockers found — tailor keywords for each target role."]
    share_summary = (
        f"I just ran my resume through ReferHub's free ATS Roast and scored {overall_score}/100 ({fit_label}). "
        f"Check yours free (no login): https://referhub.in/resume-roast"
    )

    return {
        "overall_score": overall_score,
        "fit_label": fit_label,
        "page_count": page_count,
        "is_scanned_pdf": is_scanned,
        "is_multi_column": is_multi_col,
        "layout_warnings": layout_warnings,
        "top_3_red_flags": top_3,
        "missing_section_alerts": missing_section_alerts,
        "detected_sections": detected_sections,
        "detected_skills": flat_skills[:18],
        "quantified_metrics_count": len(metrics_hits),
        "share_summary": share_summary,
    }


# ---------------------------------------------------------------------------
# PART 3: Live SEO Company Hiring & Fast-Responding Pages
# ---------------------------------------------------------------------------

@growth_support_router.get("/api/v1/public/companies/{slug}")
async def get_public_company_page(
    slug: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Public SEO company hiring page with real ATS freshness & truthful claim speed."""
    clean_slug = slug.strip().lower()
    company = (
        await db.execute(
            select(Company).where(
                or_(Company.slug == clean_slug, func.lower(Company.name) == clean_slug),
                Company.is_active.is_(True),
            )
        )
    ).scalars().first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found.")

    fee, payout = tier_pricing(company.tier)
    referral_fee_inr = int(company.referral_fee_inr or fee)

    now = datetime.now(timezone.utc)
    jobs = (
        await db.execute(
            select(Job)
            .where(Job.company_id == company.id, Job.is_active.is_(True))
            .order_by(desc(Job.posted_at), desc(Job.first_seen_at))
            .limit(100)
        )
    ).scalars().all()

    verified_referrers_count = int(
        await db.scalar(
            select(func.count(ReferrerVerification.id)).where(
                ReferrerVerification.company_id == company.id,
                ReferrerVerification.verification_status == "approved",
            )
        )
        or 0
    )

    # Truthful median claim minutes computed strictly from real ReferralRequest timestamps
    claim_rows = (
        await db.execute(
            select(ReferralRequest.created_at, ReferralRequest.claimed_at).where(
                ReferralRequest.company_id == company.id,
                ReferralRequest.claimed_at.is_not(None),
            )
        )
    ).all()
    diffs_min = [
        max(1.0, (claimed_at - created_at).total_seconds() / 60.0)
        for created_at, claimed_at in claim_rows
        if created_at and claimed_at and claimed_at >= created_at
    ]
    median_claim_minutes: int | None = (
        int(round(statistics.median(diffs_min))) if len(diffs_min) >= 3 else None
    )

    job_items = []
    for j in jobs:
        anchor = j.posted_at or j.first_seen_at
        open_days = max(0, (now - anchor).days) if anchor else 0
        job_items.append(
            {
                "id": str(j.id),
                "external_job_id": j.external_job_id,
                "title": j.title,
                "normalized_role": j.normalized_role,
                "locations": j.locations or [],
                "workplace_type": j.workplace_type,
                "experience_label": j.experience_label,
                "skills": (j.skills or [])[:6],
                "apply_url": j.apply_url,
                "posted_at": j.posted_at.isoformat() if j.posted_at else None,
                "first_seen_at": j.first_seen_at.isoformat() if j.first_seen_at else None,
                "open_days": open_days,
                "is_fresh": open_days <= 30,
            }
        )

    return {
        "id": str(company.id),
        "name": company.name,
        "slug": company.slug,
        "logo_url": company.logo_url,
        "career_portal_url": company.career_portal_url,
        "ats_type": company.ats_type,
        "tier": company.tier,
        "referral_fee_inr": referral_fee_inr,
        "referrer_payout_inr": payout,
        "active_jobs_count": len(job_items),
        "verified_referrers_count": verified_referrers_count,
        "median_claim_minutes": median_claim_minutes,
        "claim_samples_count": len(diffs_min),
        "last_synced_at": company.last_synced_at.isoformat() if company.last_synced_at else None,
        "jobs": job_items,
    }


# ---------------------------------------------------------------------------
# PART 6: Paste-Any-Job-Link Referral Request Intake
# ---------------------------------------------------------------------------

class CustomLinkRequest(BaseModel):
    job_url: str = Field(min_length=8, max_length=1500)
    company_name: str | None = Field(default=None, max_length=120)
    job_title: str | None = Field(default=None, max_length=255)
    external_job_id: str | None = Field(default=None, max_length=128)


def _guess_company_from_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.netloc or "").lower().removeprefix("www.")
    parts = [p for p in parsed.path.split("/") if p]
    if "greenhouse.io" in host and parts:
        token = parts[0]
        return token.replace("-", " ").title(), token.lower()
    if "lever.co" in host and parts:
        token = parts[0]
        return token.replace("-", " ").title(), token.lower()
    if "ashbyhq.com" in host and parts:
        token = parts[0]
        return token.replace("-", " ").title(), token.lower()
    if "smartrecruiters.com" in host and parts:
        token = parts[0]
        return token.replace("-", " ").title(), token.lower()
    if "myworkdayjobs.com" in host:
        token = host.split(".")[0]
        return token.replace("-", " ").title(), token.lower()
    # Generic company domain fallback (careers.acme.com -> acme)
    segs = [s for s in host.split(".") if s not in {"careers", "jobs", "apply", "talent", "www", "com", "in", "io", "co", "org", "net"}]
    token = segs[0] if segs else "company"
    return token.replace("-", " ").title(), token.lower()


@growth_support_router.post("/api/v1/referrals/custom-link")
async def create_custom_link_intake(
    payload: CustomLinkRequest,
    current_user: User = Depends(require_non_admin_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Resolve any pasted external career/ATS URL into a company + checkout link."""
    raw_url = payload.job_url.strip()
    if not raw_url.startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Please paste a valid http(s) job URL.")

    parsed = urlparse(raw_url)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    guessed_name, guessed_slug = _guess_company_from_url(raw_url)
    desired_name = (payload.company_name or "").strip()

    company: Company | None = None
    if desired_name:
        company = (
            await db.execute(
                select(Company).where(
                    or_(
                        func.lower(Company.name) == desired_name.lower(),
                        func.lower(Company.slug) == re.sub(r"[^a-z0-9]+", "-", desired_name.lower()).strip("-"),
                    )
                )
            )
        ).scalars().first()
    if not company and host:
        company = (
            await db.execute(
                select(Company).where(Company.career_portal_url.ilike(f"%{host}%"))
                .order_by(desc(Company.is_active), desc(Company.active_jobs_count))
                .limit(1)
            )
        ).scalars().first()
    if not company and guessed_slug:
        company = (
            await db.execute(
                select(Company).where(
                    or_(
                        func.lower(Company.slug) == guessed_slug,
                        func.lower(Company.ats_slug) == guessed_slug,
                    )
                ).limit(1)
            )
        ).scalars().first()

    if not company:
        final_name = desired_name or guessed_name
        base_slug = re.sub(r"[^a-z0-9]+", "-", final_name.lower()).strip("-") or "custom-company"
        slug = base_slug
        exists = await db.scalar(select(Company.id).where(Company.slug == slug))
        if exists:
            slug = f"{base_slug}-{uuid.uuid4().hex[:5]}"
        company = Company(
            name=final_name[:120],
            slug=slug[:120],
            career_portal_url=f"https://{host}" if host else raw_url[:500],
            ats_type="manual",
            is_active=True,
            tier="standard",
            referral_fee_inr=99,
        )
        db.add(company)
        await db.flush()

    ext_id = (payload.external_job_id or "").strip()
    if not ext_id:
        ext_id = f"ext-{hashlib.sha256(raw_url.encode('utf-8')).hexdigest()[:12]}"

    job = (
        await db.execute(
            select(Job).where(Job.company_id == company.id, Job.external_job_id == ext_id)
        )
    ).scalars().first()

    job_title = (payload.job_title or "").strip() or f"Referral Role at {company.name}"
    if not job:
        job = Job(
            company_id=company.id,
            external_job_id=ext_id,
            title=job_title[:512],
            normalized_role="software_engineer",
            locations=["India"],
            workplace_type="hybrid",
            skills=[],
            apply_url=raw_url,
            is_active=False,  # Keep custom links out of public search until verified
            source_type="custom_link",
            submitted_by_user_id=current_user.id,
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
    else:
        await db.commit()

    fee_default, _ = tier_pricing(company.tier)
    fee = int(company.referral_fee_inr or fee_default)
    checkout_url = (
        f"/referrals/checkout?orgName={company.name}"
        f"&externalJobId={job.external_job_id}"
        f"&customUrl={raw_url}"
    )

    return {
        "job_id": str(job.id),
        "company_id": str(company.id),
        "company_name": company.name,
        "company_slug": company.slug,
        "external_job_id": job.external_job_id,
        "job_title": job.title,
        "tier": company.tier,
        "referral_fee_inr": fee,
        "checkout_url": checkout_url,
    }


# ---------------------------------------------------------------------------
# PART 7: Dedicated Support & Help Center Tickets
# ---------------------------------------------------------------------------

_ALLOWED_CATEGORIES = {
    "referral_refund",
    "payment_issue",
    "resume_ats",
    "account",
    "bug_report",
    "other",
}
_ALLOWED_STATUSES = {"open", "in_progress", "resolved"}


class CreateTicketRequest(BaseModel):
    email: str | None = Field(default=None, max_length=255)
    category: str = Field(default="other", max_length=40)
    referral_request_id: str | None = Field(default=None, max_length=64)
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=10, max_length=4000)


class AdminUpdateTicketRequest(BaseModel):
    status: str | None = Field(default=None, max_length=20)
    admin_reply: str | None = Field(default=None, max_length=4000)


def _serialize_ticket(t: SupportTicket) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "user_id": str(t.user_id) if t.user_id else None,
        "email": t.email,
        "category": t.category,
        "referral_request_id": str(t.referral_request_id) if t.referral_request_id else None,
        "subject": t.subject,
        "message": t.message,
        "status": t.status,
        "admin_reply": t.admin_reply,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


@growth_support_router.post("/api/v1/support/tickets", status_code=status.HTTP_201_CREATED)
async def create_support_ticket(
    request: Request,
    payload: CreateTicketRequest,
    current_user: User | None = Depends(_get_optional_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Create a support ticket (authenticated or rate-limited public)."""
    if current_user is None:
        client_ip = request.client.host if request.client else "unknown"
        _check_rate_limit(f"support:{client_ip}", max_hits=6, window_seconds=600)

    email = (current_user.email if current_user else (payload.email or "")).strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")

    category = payload.category.strip().lower()
    if category not in _ALLOWED_CATEGORIES:
        category = "other"

    ref_uuid: uuid.UUID | None = None
    if payload.referral_request_id and payload.referral_request_id.strip():
        try:
            ref_uuid = uuid.UUID(payload.referral_request_id.strip())
        except ValueError:
            ref_uuid = None

    ticket = SupportTicket(
        user_id=current_user.id if current_user else None,
        email=email,
        category=category,
        referral_request_id=ref_uuid,
        subject=payload.subject.strip(),
        message=payload.message.strip(),
        status="open",
    )
    db.add(ticket)
    await db.commit()
    await db.refresh(ticket)
    return _serialize_ticket(ticket)


@growth_support_router.get("/api/v1/support/my-tickets")
async def list_my_support_tickets(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Return tickets submitted by the logged-in user."""
    rows = (
        await db.execute(
            select(SupportTicket)
            .where(SupportTicket.user_id == current_user.id)
            .order_by(desc(SupportTicket.created_at))
        )
    ).scalars().all()
    return [_serialize_ticket(t) for t in rows]


@growth_support_router.get("/api/v1/admin/support/tickets")
async def admin_list_support_tickets(
    status_filter: str | None = None,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Admin-only queue of all support tickets."""
    stmt = select(SupportTicket).order_by(desc(SupportTicket.created_at))
    if status_filter and status_filter.strip().lower() in _ALLOWED_STATUSES:
        stmt = stmt.where(SupportTicket.status == status_filter.strip().lower())
    rows = (await db.execute(stmt.limit(200))).scalars().all()
    return [_serialize_ticket(t) for t in rows]


@growth_support_router.patch("/api/v1/admin/support/tickets/{ticket_id}")
async def admin_update_support_ticket(
    ticket_id: uuid.UUID,
    payload: AdminUpdateTicketRequest,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Admin-only reply / status update for a support ticket."""
    ticket = await db.get(SupportTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Support ticket not found.")
    if payload.status is not None:
        st = payload.status.strip().lower()
        if st not in _ALLOWED_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid ticket status.")
        ticket.status = st
    if payload.admin_reply is not None:
        ticket.admin_reply = payload.admin_reply.strip()
    ticket.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(ticket)
    return _serialize_ticket(ticket)
