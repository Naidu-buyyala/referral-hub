import io
import re
from pathlib import Path

from pypdf import PdfReader

from app.db.models import CandidateProfile, ReferrerVerification, User
from app.schemas.auth import (
    CandidateProfileOut,
    ReferrerVerificationOut,
    UserOut,
)

# Compiled regex rules for cleaning common PDF tokenization spacing glitches
_RESUME_CLEAN_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bFast\s+API\b", re.IGNORECASE), "FastAPI"),
    (re.compile(r"\bNo\s+SQL\b", re.IGNORECASE), "NoSQL"),
    (re.compile(r"\bGen\s+AI\b", re.IGNORECASE), "GenAI"),
    (re.compile(r"\bGit\s+Lab\b", re.IGNORECASE), "GitLab"),
    (re.compile(r"\bGit\s+Hub\b", re.IGNORECASE), "GitHub"),
    (re.compile(r"\bElastic\s+Search\b", re.IGNORECASE), "Elasticsearch"),
    (re.compile(r"\bPostgre\s+SQL\b", re.IGNORECASE), "PostgreSQL"),
    (re.compile(r"\bMongo\s+DB\b", re.IGNORECASE), "MongoDB"),
    (re.compile(r"\bNode\.?\s+js\b", re.IGNORECASE), "Node.js"),
    (re.compile(r"\bReact\.?\s+js\b", re.IGNORECASE), "React.js"),
    (re.compile(r"\bCI\s*/\s*CD\b", re.IGNORECASE), "CI/CD"),
    (re.compile(r"\bDev\s+Ops\b", re.IGNORECASE), "DevOps"),
    (re.compile(r"\bGraph\s+QL\b", re.IGNORECASE), "GraphQL"),
    (re.compile(r"\bType\s+Script\b", re.IGNORECASE), "TypeScript"),
    (re.compile(r"\bJava\s+Script\b", re.IGNORECASE), "JavaScript"),
    (re.compile(r"\bbackendservices\b", re.IGNORECASE), "backend services"),
    (re.compile(r"\bfrontendservices\b", re.IGNORECASE), "frontend services"),
    (re.compile(r"\bmicroservicesbased\b", re.IGNORECASE), "microservices-based"),
)
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def clean_resume_text(text: str | None) -> str:
    """Normalize common PDF extraction spacing artifacts while preserving line breaks."""
    if not text:
        return ""
    cleaned = text
    for pattern, replacement in _RESUME_CLEAN_RULES:
        cleaned = pattern.sub(replacement, cleaned)
    # Collapse repeated spaces/tabs per line without touching line breaks
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in cleaned.splitlines()]
    return "\n".join(lines).strip()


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
    if profile.skills and len(profile.skills) >= 3:
        score += 15
    if profile.linkedin_url and profile.linkedin_url.strip().startswith(("http://", "https://")):
        score += 10
    if profile.bio_pitch and len(profile.bio_pitch.strip()) >= 20:
        score += 10
    if profile.resume_file_path:
        score += 25
    return min(100, score)


def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract clean plain text from an uploaded PDF resume."""
    reader = PdfReader(io.BytesIO(file_bytes))
    chunks: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            chunks.append(clean_resume_text(text))
    return "\n\n".join(chunks).strip()


_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9._%-]+/?", re.IGNORECASE)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9._-]+/?", re.IGNORECASE)
_EXP_YEARS_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:experience|exp)", re.IGNORECASE)
_INDIA_CITY_RE = re.compile(
    r"\b(Bengaluru|Bangalore|Hyderabad|Pune|Chennai|Gurugram|Gurgaon|Noida|Mumbai|New Delhi|Delhi|Kolkata|Ahmedabad|Kochi|Jaipur|Indore|Coimbatore)\b",
    re.IGNORECASE,
)
_CITY_CANON = {"bangalore": "Bengaluru", "gurgaon": "Gurugram"}


def parse_profile_fields_from_resume(text: str) -> dict[str, object]:
    """Deterministically extract profile fields from cleaned resume text (zero fabrication)."""
    from app.fetchers.utils import extract_skills

    cleaned = clean_resume_text(text)
    if not cleaned:
        return {}

    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    fields: dict[str, object] = {}

    skills = [clean_resume_text(s) for s in extract_skills(cleaned, max_skills=15)]
    if skills:
        fields["skills"] = skills

    li_match = _LINKEDIN_RE.search(cleaned)
    if li_match:
        url = li_match.group(0).rstrip(".,;)")
        if not url.startswith("http"):
            url = f"https://{url}"
        fields["linkedin_url"] = url

    gh_match = _GITHUB_RE.search(cleaned)
    if gh_match:
        url = gh_match.group(0).rstrip(".,;)")
        if not url.startswith("http"):
            url = f"https://{url}"
        fields["github_url"] = url

    exp_match = _EXP_YEARS_RE.search(cleaned)
    if exp_match:
        try:
            yrs = float(exp_match.group(1))
            if 0 < yrs <= 50:
                fields["total_experience_years"] = yrs
        except ValueError:
            pass

    city_match = _INDIA_CITY_RE.search(cleaned)
    if city_match:
        raw_city = city_match.group(1)
        fields["current_location"] = _CITY_CANON.get(raw_city.lower(), raw_city.title())

    # Headline: pick a short, role-like line near the top or combine role + top skills
    role_hint = re.compile(
        r"\b(engineer|developer|architect|manager|analyst|scientist|designer|consultant|lead|intern|sde|devops|qa|tester)\b",
        re.IGNORECASE,
    )
    headline_line = None
    for ln in lines[:12]:
        if 8 <= len(ln) <= 100 and role_hint.search(ln) and "@" not in ln and "http" not in ln.lower():
            headline_line = ln
            break
    if headline_line:
        fields["headline"] = headline_line[:255]
    elif skills:
        fields["headline"] = f"Software Professional | {', '.join(skills[:3])}"[:255]

    # Full name: first clean alphabetic line near the very top (skip emails, phones, section headers)
    _section_words = {
        "profile", "summary", "objective", "skills", "technical", "experience",
        "work", "education", "projects", "certifications", "resume", "cv", "contact",
    }
    for ln in lines[:5]:
        if "@" in ln or "http" in ln.lower() or any(ch.isdigit() for ch in ln):
            continue
        words = [w for w in re.split(r"\s+", ln.strip()) if w]
        if 2 <= len(words) <= 6 and all(re.match(r"^[A-Za-z.]+$", w) for w in words):
            if any(w.lower() in _section_words for w in words):
                continue
            fields["full_name"] = ln.title() if ln.isupper() else ln
            break

    # Current company: look for "Role at Company" OR "Role – Company <date>" in WORK EXPERIENCE
    at_match = re.search(
        r"(?:engineer|developer|architect|manager|analyst|scientist|lead|consultant)\s+at\s+([A-Z][A-Za-z0-9 &.,-]{1,40})",
        cleaned,
    )
    if at_match:
        comp = at_match.group(1).strip(" .,-")
        if 2 <= len(comp) <= 60:
            fields["current_company"] = comp
    else:
        exp_sec = re.search(
            r"(?:WORK EXPERIENCE|EXPERIENCE|EMPLOYMENT)\s*\n([^\n]+)",
            cleaned,
            re.IGNORECASE,
        )
        if exp_sec:
            first_role_line = exp_sec.group(1).strip()
            dash_match = re.search(
                r"[–—\-]\s*([A-Z][A-Za-z0-9&. ]{1,40}?)(?:\s+\d{1,2}/\d{4}|\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)|\s*\||$)",
                first_role_line,
            )
            if dash_match:
                comp = dash_match.group(1).strip(" .,-|")
                if 2 <= len(comp) <= 60:
                    fields["current_company"] = comp

    # Improve headline if the summary/experience starts with a clear role title
    if fields.get("headline") == f"Software Professional | {', '.join(skills[:3])}"[:255] if skills else False:
        role_title_match = re.search(
            r"\b((?:Senior|Lead|Principal|Staff|Associate|Junior)?\s*(?:Software|Backend|Frontend|Full[\s-]?Stack|Data|ML|AI|DevOps|Cloud|Platform)\s+(?:Engineer|Developer|Architect|Scientist|Analyst))\b",
            cleaned,
            re.IGNORECASE,
        )
        if role_title_match and skills:
            fields["headline"] = f"{role_title_match.group(1).strip()} | {', '.join(skills[:3])}"[:255]

    # Concise factual default referral pitch from extracted real fields
    parts: list[str] = []
    if fields.get("headline"):
        parts.append(str(fields["headline"]).rstrip(".") + ".")
    if fields.get("total_experience_years"):
        parts.append(f"Bringing {fields['total_experience_years']}+ years of hands-on experience.")
    if skills:
        parts.append(f"Core skills: {', '.join(skills[:6])}.")
    if fields.get("current_location"):
        parts.append(f"Based in {fields['current_location']}.")
    pitch = " ".join(parts).strip()
    if len(pitch) >= 20:
        fields["bio_pitch"] = pitch

    return fields


def serialize_profile(profile: CandidateProfile) -> CandidateProfileOut:
    """Convert ORM CandidateProfile to Pydantic output schema without leaking raw resume text."""
    from app.core.security import sign_upload_url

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
        current_salary_lpa=profile.current_salary_lpa,
        expected_salary_lpa=profile.expected_salary_lpa,
        notice_period=getattr(profile, "notice_period", None) or "30_days",
        skills=[clean_resume_text(s) for s in (profile.skills or []) if clean_resume_text(s)],
        linkedin_url=profile.linkedin_url,
        github_url=profile.github_url,
        portfolio_url=profile.portfolio_url,
        resume_filename=filename,
        resume_url=sign_upload_url("resumes", filename) if filename else None,
        resume_extracted_text=None,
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
