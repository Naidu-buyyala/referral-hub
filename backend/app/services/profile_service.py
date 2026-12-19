import io
from pathlib import Path

from pypdf import PdfReader

from app.db.models import CandidateProfile, ReferrerVerification, User
from app.schemas.auth import (
    CandidateProfileOut,
    ReferrerVerificationOut,
    UserOut,
)


def calculate_completion_percentage(profile: CandidateProfile) -> int:
    """Calculate 0-100% candidate profile completeness across core fields + resume."""
    score = 0
    if profile.headline and len(profile.headline.strip()) >= 5:
        score += 10
    if profile.current_company and len(profile.current_company.strip()) >= 2:
        score += 10
    if (profile.total_experience_years or 0.0) > 0.0:
        score += 10
    if profile.current_location and len(profile.current_location.strip()) >= 2:
        score += 10
    if profile.preferred_locations and len(profile.preferred_locations) >= 1:
        score += 10
    if profile.skills and len(profile.skills) >= 3:
        score += 15
    if profile.linkedin_url and profile.linkedin_url.strip().startswith(("http://", "https://")):
        score += 10
    if profile.bio_pitch and len(profile.bio_pitch.strip()) >= 20:
        score += 10
    if profile.resume_file_path:
        score += 15
    return min(100, score)


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract clean plain text from an uploaded PDF resume."""
    reader = PdfReader(io.BytesIO(file_bytes))
    chunks: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            chunks.append(text.strip())
    return "\n\n".join(chunks).strip()


def serialize_profile(profile: CandidateProfile) -> CandidateProfileOut:
    """Convert ORM CandidateProfile to Pydantic output schema."""
    filename = Path(profile.resume_file_path).name if profile.resume_file_path else None
    pct = calculate_completion_percentage(profile)
    return CandidateProfileOut(
        id=profile.id,
        user_id=profile.user_id,
        headline=profile.headline,
        current_company=profile.current_company,
        total_experience_years=profile.total_experience_years,
        current_location=profile.current_location,
        preferred_locations=list(profile.preferred_locations or []),
        skills=list(profile.skills or []),
        linkedin_url=profile.linkedin_url,
        github_url=profile.github_url,
        portfolio_url=profile.portfolio_url,
        resume_filename=filename,
        resume_extracted_text=profile.resume_extracted_text,
        bio_pitch=profile.bio_pitch,
        completion_percentage=pct,
        meets_referral_gate=pct >= 80,
    )


def serialize_verification(verif: ReferrerVerification) -> ReferrerVerificationOut:
    """Convert ORM ReferrerVerification to Pydantic output schema."""
    return ReferrerVerificationOut(
        id=verif.id,
        user_id=verif.user_id,
        company_id=verif.company_id,
        company_name=verif.company.name if verif.company else "",
        company_slug=verif.company.slug if verif.company else "",
        work_email=verif.work_email,
        work_email_verified=verif.work_email_verified,
        department_or_title=verif.department_or_title,
        employee_tenure_years=verif.employee_tenure_years,
        verification_status=verif.verification_status,  # type: ignore[arg-type]
        verified_at=verif.verified_at,
    )


def serialize_user(user: User) -> UserOut:
    """Convert ORM User (with preloaded relationships) to UserOut."""
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        role_mode=user.role_mode,
        is_admin=user.is_admin,
        wallet_credits_inr=user.wallet_credits_inr,
        created_at=user.created_at,
        candidate_profile=(
            serialize_profile(user.candidate_profile) if user.candidate_profile else None
        ),
        referrer_verification=(
            serialize_verification(user.referrer_verification)
            if user.referrer_verification
            else None
        ),
    )
