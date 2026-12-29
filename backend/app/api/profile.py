from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.db.models import CandidateProfile, User
from app.db.session import get_db
from app.fetchers.utils import extract_skills
from app.schemas.auth import (
    CandidateProfileOut,
    CandidateProfileUpdate,
    ResumeUploadResponse,
)
from app.services.profile_service import (
    calculate_completion_percentage,
    clean_resume_text,
    extract_text_from_pdf,
    parse_profile_fields_from_resume,
    serialize_profile,
)

router = APIRouter(prefix="/api/v1/profile", tags=["profile"])

UPLOADS_DIR = Path(__file__).resolve().parents[2] / "uploads" / "resumes"
MAX_RESUME_BYTES = 5 * 1024 * 1024  # 5 MB


async def _get_or_create_profile(db: AsyncSession, user: User) -> CandidateProfile:
    stmt = select(CandidateProfile).where(CandidateProfile.user_id == user.id)
    profile = (await db.execute(stmt)).scalar_one_or_none()
    if profile is None:
        profile = CandidateProfile(user_id=user.id, preferred_locations=[], skills=[])
        db.add(profile)
        await db.flush()
    return profile


@router.get("/me", response_model=CandidateProfileOut)
async def get_my_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CandidateProfileOut:
    """Fetch the authenticated user's candidate profile."""
    profile = await _get_or_create_profile(db, current_user)
    await db.commit()
    return serialize_profile(profile)


@router.put("/me", response_model=CandidateProfileOut)
async def update_my_profile(
    payload: CandidateProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CandidateProfileOut:
    """Update candidate profile fields and dynamically recalculate completion %."""
    profile = await _get_or_create_profile(db, current_user)

    profile.headline = payload.headline.strip() if payload.headline else None
    profile.current_company = (
        payload.current_company.strip() if payload.current_company else None
    )
    profile.total_experience_years = float(payload.total_experience_years or 0.0)
    profile.current_location = (
        payload.current_location.strip() if payload.current_location else None
    )
    profile.preferred_locations = [
        loc.strip() for loc in payload.preferred_locations if loc and loc.strip()
    ]
    profile.current_salary_lpa = payload.current_salary_lpa
    profile.expected_salary_lpa = payload.expected_salary_lpa
    if payload.notice_period in {"immediate", "15_days", "30_days", "60_days", "90_days"}:
        profile.notice_period = payload.notice_period
    profile.skills = list(
        dict.fromkeys(skill.strip() for skill in payload.skills if skill and skill.strip())
    )
    profile.linkedin_url = payload.linkedin_url.strip() if payload.linkedin_url else None
    profile.github_url = payload.github_url.strip() if payload.github_url else None
    profile.portfolio_url = payload.portfolio_url.strip() if payload.portfolio_url else None
    profile.bio_pitch = payload.bio_pitch.strip() if payload.bio_pitch else None

    profile.completion_percentage = calculate_completion_percentage(profile)
    await db.commit()
    await db.refresh(profile)
    return serialize_profile(profile)


@router.post("/resume", response_model=ResumeUploadResponse)
async def upload_resume_pdf(
    file: UploadFile = File(...),
    save_to_profile: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ResumeUploadResponse:
    """Accept PDF resume (<=5MB), extract text via pypdf, detect skills, and optionally update profile."""
    filename = file.filename or "resume.pdf"
    if not filename.lower().endswith(".pdf") and file.content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files (.pdf) are supported",
        )

    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file is empty",
        )
    if len(content) > MAX_RESUME_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Resume PDF exceeds the 5 MB size limit",
        )
    if not content[:5].startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid PDF header — please upload a valid PDF document",
        )

    try:
        extracted_text = extract_text_from_pdf(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not parse PDF resume: {type(exc).__name__}",
        ) from exc

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in Path(filename).stem)
    suffix = uuid.uuid4().hex[:6]
    dest_name = f"{current_user.id}_{safe_stem[:45] or 'resume'}_{suffix}.pdf"
    dest_path = UPLOADS_DIR / dest_name
    dest_path.write_bytes(content)

    detected_skills = [clean_resume_text(s) for s in extract_skills(extracted_text, max_skills=15)]

    profile = await _get_or_create_profile(db, current_user)
    if save_to_profile:
        profile.resume_file_path = str(dest_path)
        profile.resume_extracted_text = extracted_text

        # Merge newly detected skills while keeping user's existing skills first
        merged_skills = list(profile.skills or [])
        existing_lower = {s.lower() for s in merged_skills}
        for skill in detected_skills:
            if skill.lower() not in existing_lower:
                merged_skills.append(skill)
                existing_lower.add(skill.lower())
        profile.skills = merged_skills
        profile.completion_percentage = calculate_completion_percentage(profile)

        await db.commit()
        await db.refresh(profile)

    from app.core.security import sign_upload_url

    return ResumeUploadResponse(
        profile=serialize_profile(profile),
        detected_skills=detected_skills,
        extracted_chars=len(extracted_text),
        resume_filename=dest_name,
        resume_url=sign_upload_url("resumes", dest_name),
        saved_to_profile=save_to_profile,
    )


@router.post("/autofill-from-resume")
async def autofill_profile_from_resume(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """One-click auto-fill of candidate profile fields from the already-uploaded PDF resume."""
    profile = await _get_or_create_profile(db, current_user)
    if not profile.resume_extracted_text and not profile.resume_file_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please upload a PDF resume first.",
        )

    text = profile.resume_extracted_text or ""
    if not text and profile.resume_file_path:
        p = Path(profile.resume_file_path)
        if p.exists():
            text = extract_text_from_pdf(p.read_bytes())
            profile.resume_extracted_text = text

    extracted = parse_profile_fields_from_resume(text)
    updated_fields: list[str] = []

    full_name = extracted.get("full_name")
    if isinstance(full_name, str) and len(full_name.strip()) >= 2:
        current_user.full_name = full_name.strip()[:120]
        updated_fields.append("full_name")

    for field in (
        "headline",
        "current_company",
        "total_experience_years",
        "current_location",
        "linkedin_url",
        "github_url",
        "bio_pitch",
    ):
        val = extracted.get(field)
        if val is not None and val != "":
            setattr(profile, field, val)
            updated_fields.append(field)

    new_skills = extracted.get("skills")
    if isinstance(new_skills, list) and new_skills:
        merged = [clean_resume_text(s) for s in (profile.skills or []) if clean_resume_text(s)]
        seen = {s.lower() for s in merged}
        for s in new_skills:
            if isinstance(s, str) and s.lower() not in seen:
                merged.append(s)
                seen.add(s.lower())
        profile.skills = merged
        updated_fields.append("skills")

    profile.completion_percentage = calculate_completion_percentage(profile)
    await db.commit()
    await db.refresh(profile)

    return {
        "profile": serialize_profile(profile),
        "updated_fields": updated_fields,
    }
