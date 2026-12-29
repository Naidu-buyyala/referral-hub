"""API endpoints for ₹49/month Pro Subscription, Job-Specific Resume Tailor,
Shortlist Scorer, ATS PDF Export, Interview Prep, Invite Loop, and Trust Stats.
"""
from __future__ import annotations

import secrets
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_non_admin_user
from app.core.security import get_current_user
from app.db.models import CandidateProfile, Company, Job, JobResume, ReferralRequest, User
from app.db.session import get_db
from app.services.pro_service import (
    PRO_PLAN_PRICE_INR,
    ensure_invite_code,
    generate_ats_pdf_bytes,
    generate_interview_prep,
    get_active_subscription,
    grant_pro_days,
    is_user_pro,
    score_resume_for_job,
    tailor_resume_for_job,
    tier_pricing,
)

router = APIRouter(prefix="/api/v1", tags=["pro"])


class VerifySubscriptionRequest(BaseModel):
    payment_order_id: str
    payment_id: str | None = None


class TailorUpdateRequest(BaseModel):
    summary: str | None = None
    skills: list[str] | None = None
    skill_groups: list[dict[str, Any]] | None = None
    experience_bullets: list[str] | None = None
    experience: list[dict[str, Any]] | None = None
    projects: list[dict[str, Any]] | None = None
    education: list[dict[str, Any]] | None = None
    certifications: list[dict[str, Any]] | None = None
    custom_sections: list[dict[str, Any]] | None = None
    template_id: str | None = None


class SkipRequestBody(BaseModel):
    skip_reason: str | None = None


@router.post("/subscriptions/create-order")
async def create_pro_order(
    current_user: User = Depends(require_non_admin_user),
) -> dict[str, Any]:
    """Create a ₹49 Razorpay sandbox order for ReferHub Pro."""
    order_id = f"order_pro_{secrets.token_hex(8)}"
    return {
        "order_id": order_id,
        "amount_inr": PRO_PLAN_PRICE_INR,
        "amount_paise": PRO_PLAN_PRICE_INR * 100,
        "currency": "INR",
        "plan": "pro",
        "period_days": 30,
        "user_email": current_user.email,
    }


@router.post("/subscriptions/verify")
async def verify_pro_subscription(
    payload: VerifySubscriptionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Activate ReferHub Pro for 30 days after sandbox/live payment verification."""
    payment_id = payload.payment_id or f"pay_pro_{secrets.token_hex(8)}"
    sub = await grant_pro_days(
        db,
        current_user.id,
        days=30,
        order_id=payload.payment_order_id,
        payment_id=payment_id,
        amount_inr=PRO_PLAN_PRICE_INR,
    )
    return {
        "is_pro": True,
        "plan": sub.plan,
        "status": sub.status,
        "amount_inr": sub.amount_inr,
        "auto_renew": False,
        "plan_label": "30-Day Job Hunt Pass — ₹49 (One-Time UPI Payment · No Auto-Renew)",
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
        "payment_order_id": sub.payment_order_id,
        "payment_id": sub.payment_id,
    }


@router.get("/subscriptions/me")
async def get_my_subscription(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sub = await get_active_subscription(db, current_user.id)
    invite_code = await ensure_invite_code(db, current_user)
    invited_count = int(
        (
            await db.execute(
                select(func.count(User.id)).where(User.referred_by_user_id == current_user.id)
            )
        ).scalar_one()
        or 0
    )
    return {
        "is_pro": sub is not None,
        "plan": "pro" if sub else "free",
        "amount_inr": PRO_PLAN_PRICE_INR,
        "auto_renew": False,
        "plan_label": "30-Day Job Hunt Pass — ₹49 (One-Time UPI Payment · No Auto-Renew)",
        "current_period_end": sub.current_period_end.isoformat() if (sub and sub.current_period_end) else None,
        "invite_code": invite_code,
        "invited_friends_count": invited_count,
        "free_months_earned": int(current_user.pro_credits_months or 0),
    }


@router.get("/jobs/{job_id}/resume-score")
async def get_job_resume_score(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    job = (
        await db.execute(
            select(Job).options(selectinload(Job.company)).where(Job.id == job_id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    profile = (
        await db.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == current_user.id)
        )
    ).scalar_one_or_none()

    from app.services.ats_scorer import compute_ats_score, ensure_jd_requirements_cached

    await ensure_jd_requirements_cached(db, job)
    master_scored = score_resume_for_job(profile, job, user=current_user)
    existing_jr = (
        await db.execute(
            select(JobResume).where(
                JobResume.user_id == current_user.id,
                JobResume.job_id == job.id,
            )
        )
    ).scalar_one_or_none()
    if existing_jr and isinstance(existing_jr.tailored_sections, dict):
        scored = compute_ats_score(existing_jr.tailored_sections, job, profile=profile)
    else:
        scored = master_scored

    pro = await is_user_pro(db, current_user.id)
    fee, payout = tier_pricing(job.company.tier if job.company else "standard")
    if job.company and job.company.referral_fee_inr:
        fee = int(job.company.referral_fee_inr)

    base_meta = {
        "base_score": master_scored["overall_score"],
        "is_tailored": existing_jr is not None,
        "job_resume_id": str(existing_jr.id) if existing_jr else None,
        "template_id": existing_jr.template_id if existing_jr else None,
        "fit_label": scored["fit_label"],
        "hard_gaps": scored["hard_gaps"],
        "skills_without_bullet_proof": scored["skills_without_bullet_proof"],
        "matched_with_proof": scored["matched_with_proof"],
        "missing_required": scored["missing_required"],
        "missing_preferred": scored["missing_preferred"],
    }

    if not pro:
        return {
            "job_id": str(job.id),
            "score": scored["overall_score"],
            "overall_score": scored["overall_score"],
            "missing_keyword_count": scored["missing_keyword_count"],
            "locked": True,
            "referral_fee_inr": fee,
            "referrer_payout_inr": payout,
            **base_meta,
        }

    return {
        "job_id": str(job.id),
        "locked": False,
        "referral_fee_inr": fee,
        "referrer_payout_inr": payout,
        **scored,
        **base_meta,
    }


@router.post("/jobs/{job_id}/tailor-resume")
async def tailor_job_resume(
    job_id: UUID,
    edits: TailorUpdateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not await is_user_pro(db, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Upgrade to ReferHub Pro (₹49/month) to unlock Job-Specific Resume Tailoring.",
        )

    job = (
        await db.execute(
            select(Job).options(selectinload(Job.company)).where(Job.id == job_id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    profile = (
        await db.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == current_user.id)
        )
    ).scalar_one_or_none()

    from app.services.ats_scorer import compute_ats_score, ensure_jd_requirements_cached

    await ensure_jd_requirements_cached(db, job)
    company_name = job.company.name if job.company else "Company"
    existing = (
        await db.execute(
            select(JobResume).where(
                JobResume.user_id == current_user.id,
                JobResume.job_id == job.id,
            )
        )
    ).scalar_one_or_none()

    generated = tailor_resume_for_job(current_user, profile, job, company_name)
    # CRITICAL: When loading the page (edits is None) and the user already saved edits in PostgreSQL,
    # PRESERVE existing.tailored_sections instead of overwriting them back to the untouched master resume!
    if edits is None and existing is not None and isinstance(existing.tailored_sections, dict) and existing.tailored_sections:
        sections = dict(existing.tailored_sections)
    else:
        sections = generated["tailored_sections"]
    tpl_id = "classic"
    if edits and edits.template_id and edits.template_id.strip().lower() in ("classic", "modern", "market"):
        tpl_id = edits.template_id.strip().lower()
    elif existing and existing.template_id:
        tpl_id = existing.template_id

    if edits:
        if edits.summary is not None:
            sections["summary"] = edits.summary
        if edits.skill_groups is not None:
            sections["skills"] = edits.skill_groups
            sections["skills_flat"] = [
                str(it)
                for g in edits.skill_groups
                if isinstance(g, dict)
                for it in (g.get("items") or [])
            ]
        elif edits.skills is not None:
            sections["skills_flat"] = edits.skills
        if edits.experience is not None:
            sections["experience"] = edits.experience
            sections["experience_bullets"] = [
                str(b)
                for e in edits.experience
                if isinstance(e, dict)
                for b in (e.get("bullets") or [])
            ]
        elif edits.experience_bullets is not None:
            sections["experience_bullets"] = edits.experience_bullets
        if edits.projects is not None:
            sections["projects"] = edits.projects
        if edits.education is not None:
            sections["education"] = edits.education
        if edits.certifications is not None:
            sections["certifications"] = edits.certifications
        if edits.custom_sections is not None:
            sections["custom_sections"] = edits.custom_sections

    # Re-score deterministically via the single-source-of-truth 3-layer Hybrid ATS engine
    rescore = compute_ats_score(sections, job, profile=profile)
    live_tailored_score = int(rescore["overall_score"])
    live_missing = rescore["missing_required"]

    # Only persist to DB when explicit edits are submitted (`Save & Re-Score` / `Attach`).
    # Opening the page without edits will NOT auto-save anything if the user clicks Back.
    if edits is not None:
        if existing:
            existing.base_score = generated["base_score"]
            existing.tailored_score = live_tailored_score
            existing.template_id = tpl_id
            existing.missing_keywords = live_missing
            existing.tailored_sections = sections
            jr = existing
        else:
            jr = JobResume(
                user_id=current_user.id,
                job_id=job.id,
                base_score=generated["base_score"],
                tailored_score=live_tailored_score,
                template_id=tpl_id,
                missing_keywords=live_missing,
                tailored_sections=sections,
                interview_prep={},
            )
            db.add(jr)
        await db.commit()
        await db.refresh(jr)
        jr_id_str = str(jr.id)
        jr_base = int(jr.base_score)
        jr_tailored = int(jr.tailored_score)
        jr_tpl = jr.template_id
        jr_prep = jr.interview_prep or None
    elif existing:
        jr_id_str = str(existing.id)
        jr_base = int(generated["base_score"])
        jr_tailored = int(live_tailored_score)
        jr_tpl = existing.template_id or tpl_id
        jr_prep = existing.interview_prep or None
    else:
        jr_id_str = ""
        jr_base = int(generated["base_score"])
        jr_tailored = int(live_tailored_score)
        jr_tpl = tpl_id
        jr_prep = None

    # Mark already-applied suggestions & roadmap cards with `applied: True` (keep them visible so per-box Revert works after refresh!)
    cur_summary_low = str(sections.get("summary") or "").strip().lower()
    cur_skills_low = {
        str(it).strip().lower()
        for g in (sections.get("skills") or [])
        for it in ((g.get("items") or []) if isinstance(g, dict) else [g])
    }
    cur_proj_names_low = {
        str(p.get("name") or "").strip().lower()
        for p in (sections.get("projects") or [])
        if isinstance(p, dict)
    }
    cur_bullets_low = {
        str(b).strip().lower()
        for e in (sections.get("experience") or [])
        if isinstance(e, dict)
        for b in (e.get("bullets") or [])
    }

    cur_skill_groups_norm = [
        (
            str(g.get("category") or "").strip().lower(),
            [str(it).strip().lower() for it in (g.get("items") or [])],
        )
        for g in (sections.get("skills") or [])
        if isinstance(g, dict)
    ]
    cur_exps = [e for e in (sections.get("experience") or []) if isinstance(e, dict)]
    cur_projs = [p for p in (sections.get("projects") or []) if isinstance(p, dict)]

    from app.services.pro_service import _simulate_suggestion_delta

    tagged_suggestions = []
    for s in generated.get("suggestions", []):
        kind = s.get("kind")
        is_applied = False
        if kind == "summary":
            sug_sum = str(s.get("suggested_text") or "").strip().lower()
            is_applied = bool(sug_sum and (sug_sum == cur_summary_low or sug_sum.rstrip(".") in cur_summary_low))
        elif kind == "skills_reorder":
            sug_groups = s.get("suggested_skill_groups") or []
            sug_norm = [
                (
                    str(g.get("category") or "").strip().lower(),
                    [str(it).strip().lower() for it in (g.get("items") or [])],
                )
                for g in sug_groups
                if isinstance(g, dict)
            ]
            if sug_norm and len(sug_norm) == len(cur_skill_groups_norm):
                is_applied = sug_norm == cur_skill_groups_norm
        elif kind == "bullet":
            sug_bul = str(s.get("suggested_text") or "").strip().lower()
            is_applied = bool(sug_bul and sug_bul in cur_bullets_low)
        elif kind == "reorder":
            ei = s.get("exp_index")
            sug_bul = str(s.get("suggested_text") or "").strip().lower()
            if isinstance(ei, int) and 0 <= ei < len(cur_exps):
                bullets0 = cur_exps[ei].get("bullets") or []
                is_applied = bool(bullets0 and str(bullets0[0]).strip().lower() == sug_bul)
        elif kind == "project_reorder":
            label = str(s.get("suggested_text") or "")
            if cur_projs:
                top_name = str(cur_projs[0].get("name") or "").strip().lower()
                is_applied = bool(top_name and f"'{top_name}'" in label.lower())
        item_pts = int(s.get("estimated_points") or 0)
        if not is_applied and (existing or edits is not None) and kind in ("summary", "bullet", "skill") and not str(s.get("id") or "").startswith("humanize-"):
            item_pts = _simulate_suggestion_delta(sections, job, profile, live_tailored_score, s, is_roadmap=False)
        elif is_applied:
            item_pts = 0
        tagged_suggestions.append({**s, "estimated_points": item_pts, "applied": is_applied})

    tagged_roadmap = []
    for st in generated.get("roadmap_to_95", []):
        kind = st.get("kind")
        is_applied = False
        if kind == "roadmap_skills":
            needed = [sk for sk in (st.get("skills_to_add") or []) if str(sk).strip().lower() not in cur_skills_low]
            is_applied = len(needed) == 0
        elif kind == "roadmap_project":
            pname = str((st.get("draft_project") or {}).get("name") or "").strip().lower()
            is_applied = bool(pname and pname in cur_proj_names_low)
        elif kind == "roadmap_bullet":
            dbul = str(st.get("draft_bullet") or "").strip().lower()
            is_applied = bool(dbul and dbul in cur_bullets_low)
        elif kind == "roadmap_summary":
            dsum = str(st.get("draft_summary") or "").strip().lower()
            tail = dsum.split(". ")[-1].strip().rstrip(".") if dsum else ""
            is_applied = bool(
                dsum and (
                    dsum == cur_summary_low
                    or dsum.rstrip(".") in cur_summary_low
                    or (len(tail) >= 24 and tail in cur_summary_low)
                )
            )
        rm_pts = int(st.get("estimated_points") or 0)
        rm_impact = st.get("impact")
        if kind != "roadmap_info" and (existing or edits is not None):
            if is_applied:
                rm_pts = 0
                rm_impact = "Applied"
            else:
                rm_pts = _simulate_suggestion_delta(sections, job, profile, live_tailored_score, st, is_roadmap=True)
                rm_impact = f"+{rm_pts}% ATS" if rm_pts > 0 else "Shortlist Polish"
        tagged_roadmap.append({**st, "estimated_points": rm_pts, "impact": rm_impact, "applied": is_applied})

    return {
        "id": jr_id_str,
        "job_id": str(job.id),
        "external_job_id": job.external_job_id,
        "job_title": job.title,
        "company_name": company_name,
        "job_description": job.description or "",
        "base_score": jr_base,
        "tailored_score": jr_tailored,
        "overall_score": jr_tailored,
        "fit_label": rescore["fit_label"],
        "breakdown": rescore["breakdown"],
        "hard_gaps": rescore["hard_gaps"],
        "matched_with_proof": rescore["matched_with_proof"],
        "skills_without_bullet_proof": rescore["skills_without_bullet_proof"],
        "missing_required": rescore["missing_required"],
        "missing_preferred": rescore["missing_preferred"],
        "template_id": jr_tpl,
        "matched_keywords": rescore["matched_keywords"],
        "missing_keywords": live_missing,
        "why_you_pass": rescore["why_you_pass"],
        "watch_out_for": rescore["watch_out_for"],
        "suggestions": tagged_suggestions,
        "roadmap_to_95": tagged_roadmap,
        "tailored_sections": sections,
        "master_text": (profile.resume_extracted_text if profile else "") or "",
        "interview_prep": jr_prep,
    }


@router.post("/jobs/{job_id}/score-preview")
async def preview_exact_ats_score(
    job_id: UUID,
    edits: TailorUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Stateless exact ATS score preview (NO DB write) so Live score matches saved score 100%."""
    from app.services.ats_scorer import compute_ats_score

    job = (
        await db.execute(select(Job).options(selectinload(Job.company)).where(Job.id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    profile = (
        await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == current_user.id))
    ).scalar_one_or_none()

    sections: dict[str, Any] = {
        "contact": {"full_name": current_user.full_name, "email": current_user.email, "phone": current_user.phone or ""},
        "summary": edits.summary or "",
        "skills": edits.skill_groups or [],
        "skills_flat": edits.skills or [],
        "experience": edits.experience or [],
        "experience_bullets": edits.experience_bullets or [],
        "projects": edits.projects or [],
        "education": edits.education or [],
        "certifications": edits.certifications or [],
        "custom_sections": edits.custom_sections or [],
    }
    rescore = compute_ats_score(sections, job, profile=profile)
    return {
        "overall_score": int(rescore["overall_score"]),
        "fit_label": rescore["fit_label"],
        "breakdown": rescore["breakdown"],
        "hard_gaps": rescore["hard_gaps"],
        "why_you_pass": rescore["why_you_pass"],
        "watch_out_for": rescore["watch_out_for"],
        "matched_keywords": rescore["matched_keywords"],
        "missing_keywords": rescore["missing_required"],
    }


@router.post("/jobs/{job_id}/tailor-resume/set-default")
async def set_tailored_as_default_profile_resume(
    job_id: UUID,
    edits: TailorUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Render clean unhighlighted PDF of current tailored draft and set it as the default profile resume."""
    from pathlib import Path as _P
    from app.api.profile import UPLOADS_DIR

    job = (
        await db.execute(select(Job).options(selectinload(Job.company)).where(Job.id == job_id))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    profile = (
        await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == current_user.id))
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate profile not found.")

    company_name = job.company.name if job.company else "Company"
    generated = tailor_resume_for_job(current_user, profile, job, company_name)
    sections = dict(generated["tailored_sections"])
    if edits.summary is not None:
        sections["summary"] = edits.summary
    if edits.skill_groups is not None:
        sections["skills"] = edits.skill_groups
    if edits.experience is not None:
        sections["experience"] = edits.experience
    if edits.projects is not None:
        sections["projects"] = edits.projects
    if edits.education is not None:
        sections["education"] = edits.education
    if edits.certifications is not None:
        sections["certifications"] = edits.certifications
    if edits.custom_sections is not None:
        sections["custom_sections"] = edits.custom_sections

    tpl = (edits.template_id or "classic").strip().lower()
    if tpl not in ("classic", "modern", "market"):
        tpl = "classic"

    pdf_bytes = generate_ats_pdf_bytes(
        current_user,
        job,
        company_name,
        sections,
        template_id=tpl,
        highlight_additions=False,
    )
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dest_name = f"{current_user.id}_default_tailored_{secrets.token_hex(4)}.pdf"
    dest_path = UPLOADS_DIR / dest_name
    dest_path.write_bytes(pdf_bytes)

    flat_skills = [
        str(it)
        for g in (sections.get("skills") or [])
        if isinstance(g, dict)
        for it in (g.get("items") or [])
    ]
    extracted_lines: list[str] = []
    if str(sections.get("summary") or "").strip():
        extracted_lines.extend(["SUMMARY", str(sections.get("summary") or "").strip()])
    if sections.get("skills"):
        extracted_lines.append("TECHNICAL SKILLS")
        for g in (sections.get("skills") or []):
            if isinstance(g, dict) and (g.get("items") or []):
                cat = str(g.get("category") or "Skills").strip()
                items_str = ", ".join(str(it) for it in (g.get("items") or []))
                extracted_lines.append(f"{cat}: {items_str}")
    if sections.get("experience"):
        extracted_lines.append("WORK EXPERIENCE")
        for e in (sections.get("experience") or []):
            if isinstance(e, dict):
                e_title = str(e.get("title") or "").strip()
                e_comp = str(e.get("company") or "").strip()
                e_loc = str(e.get("location") or "").strip()
                e_dates = str(e.get("dates") or "").strip()
                right = ", ".join(x for x in (e_comp, e_loc) if x)
                header = f"{e_title} | {right}".strip(" |") if right else e_title
                if e_dates:
                    header = f"{header} {e_dates}".strip()
                if header:
                    extracted_lines.append(header)
                extracted_lines.extend(f"- {b}" for b in (e.get("bullets") or []))
    if sections.get("projects"):
        extracted_lines.append("PROJECTS")
        for p in (sections.get("projects") or []):
            if isinstance(p, dict):
                tech = f" ({p.get('tech_stack')})" if p.get("tech_stack") else ""
                extracted_lines.append(f"{p.get('name', '')}{tech}".strip())
                extracted_lines.extend(f"- {b}" for b in (p.get("bullets") or []))
    if sections.get("education"):
        extracted_lines.append("EDUCATION")
        for ed in (sections.get("education") or []):
            if isinstance(ed, dict):
                inst = str(ed.get("institution") or "").strip()
                deg = str(ed.get("degree") or "").strip()
                dt = str(ed.get("dates") or "").strip()
                gr = str(ed.get("grade") or "").strip()
                if inst or deg:
                    extracted_lines.append(" | ".join(x for x in (inst, dt) if x))
                    if deg or gr:
                        extracted_lines.append(" | ".join(x for x in (deg, gr) if x))
    if sections.get("certifications"):
        extracted_lines.append("CERTIFICATIONS")
        for c in (sections.get("certifications") or []):
            if isinstance(c, dict) and str(c.get("name") or "").strip():
                det = f" - {c.get('details')}" if c.get("details") else ""
                extracted_lines.append(f"- {c.get('name')}{det}")

    profile.resume_file_path = str(dest_path)
    profile.resume_extracted_text = "\n".join(ln for ln in extracted_lines if ln.strip())
    if flat_skills:
        profile.skills = flat_skills[:30]
    await db.commit()
    return {
        "status": "updated",
        "resume_filename": dest_name,
        "resume_url": f"/uploads/resumes/{dest_name}",
    }


@router.post("/jobs/{job_id}/tailor-resume/reset")
async def reset_tailored_job_resume(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Delete the saved job-specific tailored draft so the editor reverts to the untouched master resume."""
    existing = (
        await db.execute(
            select(JobResume).where(
                JobResume.user_id == current_user.id,
                JobResume.job_id == job_id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()
    return {"status": "reset", "job_id": str(job_id)}


@router.get("/job-resumes/{resume_id}")
async def get_tailored_resume_meta(
    resume_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    jr = (
        await db.execute(
            select(JobResume).where(
                JobResume.id == resume_id,
                JobResume.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if not jr:
        raise HTTPException(status_code=404, detail="Tailored resume not found.")
    return {
        "id": str(jr.id),
        "job_id": str(jr.job_id),
        "template_id": jr.template_id or "classic",
        "base_score": int(jr.base_score or 0),
        "tailored_score": int(jr.tailored_score or 0),
    }


@router.get("/job-resumes/{resume_id}/pdf")
async def download_tailored_resume_pdf(
    resume_id: UUID,
    template: str | None = None,
    inline: bool = False,
    highlight: bool | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    jr = (
        await db.execute(
            select(JobResume).where(
                JobResume.id == resume_id,
                JobResume.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if jr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tailored resume not found.")

    job = (
        await db.execute(
            select(Job).options(selectinload(Job.company)).where(Job.id == jr.job_id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    tpl = (template or jr.template_id or "classic").strip().lower()
    if tpl not in ("classic", "modern", "market"):
        tpl = "classic"
    if template and tpl != jr.template_id:
        jr.template_id = tpl
        await db.commit()

    # Highlight additions ONLY on inline preview (never on downloaded/shared PDF!)
    show_highlight = bool(inline if highlight is None else (inline and highlight))
    master_text = ""
    if show_highlight:
        profile = (
            await db.execute(
                select(CandidateProfile).where(CandidateProfile.user_id == current_user.id)
            )
        ).scalar_one_or_none()
        master_text = (profile.resume_extracted_text if profile else "") or ""

    from app.services.ats_scorer import compute_ats_score, ensure_jd_requirements_cached

    await ensure_jd_requirements_cached(db, job)
    company_name = job.company.name if job.company else "Company"
    pdf_bytes = generate_ats_pdf_bytes(
        current_user,
        job,
        company_name,
        jr.tailored_sections or {},
        template_id=tpl,
        highlight_additions=show_highlight,
        master_text=master_text,
    )
    safe_name = f"ReferHub_{company_name}_{job.title}_{tpl}".replace(" ", "_")[:68]
    disposition = "inline" if inline else "attachment"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{safe_name}.pdf"'},
    )


@router.post("/jobs/{job_id}/interview-prep")
async def get_or_generate_interview_prep(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not await is_user_pro(db, current_user.id):
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail="Upgrade to ReferHub Pro (₹49/month) to unlock Interview Prep scripts.",
        )

    job = (
        await db.execute(
            select(Job).options(selectinload(Job.company)).where(Job.id == job_id)
        )
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")

    profile = (
        await db.execute(
            select(CandidateProfile).where(CandidateProfile.user_id == current_user.id)
        )
    ).scalar_one_or_none()

    jr = (
        await db.execute(
            select(JobResume).where(
                JobResume.user_id == current_user.id,
                JobResume.job_id == job.id,
            )
        )
    ).scalar_one_or_none()

    if jr and jr.interview_prep and jr.interview_prep.get("questions"):
        return jr.interview_prep

    from app.services.ats_scorer import compute_ats_score, ensure_jd_requirements_cached

    await ensure_jd_requirements_cached(db, job)
    company_name = job.company.name if job.company else "Company"
    scored = score_resume_for_job(profile, job)
    prep = generate_interview_prep(
        current_user, profile, job, company_name, scored["missing_keywords"]
    )
    if jr:
        jr.interview_prep = prep
    else:
        jr = JobResume(
            user_id=current_user.id,
            job_id=job.id,
            base_score=scored["score"],
            tailored_score=scored["score"],
            missing_keywords=scored["missing_keywords"],
            tailored_sections={},
            interview_prep=prep,
        )
        db.add(jr)

    await db.commit()
    return prep


@router.get("/companies/{company_id}/claim-stats")
async def get_company_claim_stats(
    company_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return historical average claim time in minutes for a company."""
    rows = (
        await db.execute(
            select(ReferralRequest.created_at, ReferralRequest.claimed_at).where(
                ReferralRequest.company_id == company_id,
                ReferralRequest.claimed_at.is_not(None),
            )
        )
    ).all()
    diffs = [
        max(1, int((claimed_at - created_at).total_seconds() / 60))
        for created_at, claimed_at in rows
        if claimed_at and created_at and claimed_at >= created_at
    ]
    avg_minutes = round(sum(diffs) / len(diffs)) if diffs else None
    comp = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
    fee, payout = tier_pricing(comp.tier if comp else "standard")
    if comp and comp.referral_fee_inr:
        fee = int(comp.referral_fee_inr)
    return {
        "company_id": str(company_id),
        "avg_claim_minutes": avg_minutes,
        "claims_sampled": len(diffs),
        "referral_fee_inr": fee,
        "referrer_payout_inr": payout,
    }


@router.post("/referrals/{request_id}/skip")
async def skip_referral_request(
    request_id: UUID,
    body: SkipRequestBody,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Optional 1-tap skip reason recorded by a referrer (visible to Pro candidates)."""
    verif = current_user.referrer_verification
    if not verif or verif.verification_status != "approved":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approved referrer status required.",
        )
    req = (
        await db.execute(
            select(ReferralRequest).where(
                ReferralRequest.id == request_id,
                ReferralRequest.company_id == verif.company_id,
            )
        )
    ).scalar_one_or_none()
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found.")
    req.skip_reason = (body.skip_reason or "").strip()[:160] or None
    await db.commit()
    return {"ok": True, "request_id": str(req.id), "skip_reason": req.skip_reason}
