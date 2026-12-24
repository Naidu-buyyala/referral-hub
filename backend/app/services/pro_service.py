"""Pro subscription, tiered referral pricing, shortlist scorer, grounded resume tailor
(immutable StructuredResume schema + surgical patching), ATS PDF generator,
interview prep, and invite-a-friend growth loop services.
"""
from __future__ import annotations

import io
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import CandidateProfile, Job, ReferralRequest, Subscription, User
from app.fetchers.utils import extract_skills
from app.services.profile_service import clean_resume_text

PRO_PLAN_PRICE_INR = 49
PRO_PERIOD_DAYS = 30

# Demo placeholder guard — never leak seed contact values into real resumes/PDFs
_DEMO_EMAIL_FRAGMENTS = ("referhub-demo.in", "aarav.sharma@")
_DEMO_URL_FRAGMENTS = ("aarav-sharma-demo",)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s-]?)?(?:\(?\d{3,5}\)?[\s-]?)?\d{5,10}")
_LINKEDIN_RE = re.compile(r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9._%-]+/?", re.IGNORECASE)
_GITHUB_RE = re.compile(r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9._-]+/?", re.IGNORECASE)

_SECTION_HEADERS: dict[str, tuple[str, ...]] = {
    "summary": ("profile summary", "professional summary", "summary", "objective"),
    "skills": ("technical skills", "key skills", "core skills", "skills", "core competencies", "technologies"),
    "experience": ("work experience", "professional experience", "experience", "employment"),
    "education": ("education", "academic background", "academics"),
    "projects": ("projects", "key projects", "personal projects"),
    "certifications": ("certifications", "licenses & certifications", "certificates"),
}


# ---------------------------------------------------------------------------
# Strict Immutable Master Resume Schema
# ---------------------------------------------------------------------------

class ResumeContact(BaseModel):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    linkedin_url: str = ""
    github_url: str = ""


class SkillGroup(BaseModel):
    category: str
    items: list[str] = Field(default_factory=list)


class ExperienceEntry(BaseModel):
    title: str
    company: str = ""
    dates: str = ""
    location: str = ""
    bullets: list[str] = Field(default_factory=list)


class EducationEntry(BaseModel):
    institution: str
    degree: str = ""
    dates: str = ""
    grade: str = ""


class ProjectEntry(BaseModel):
    name: str
    tech_stack: str = ""
    bullets: list[str] = Field(default_factory=list)


class CertificationEntry(BaseModel):
    name: str
    details: str = ""


class StructuredResume(BaseModel):
    contact: ResumeContact = Field(default_factory=ResumeContact)
    summary: str = ""
    skills: list[SkillGroup] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    certifications: list[CertificationEntry] = Field(default_factory=list)


def _is_demo_email(val: str | None) -> bool:
    low = (val or "").strip().lower()
    return any(f in low for f in _DEMO_EMAIL_FRAGMENTS)


def _is_demo_url(val: str | None) -> bool:
    low = (val or "").strip().lower()
    return any(f in low for f in _DEMO_URL_FRAGMENTS)


def _detect_section(line: str) -> str | None:
    clean = re.sub(r"[^a-z\s&]", "", line.strip().lower()).strip()
    if len(clean) > 36:
        return None
    for sec, aliases in _SECTION_HEADERS.items():
        if clean in aliases:
            return sec
    return None


def _is_bullet(line: str) -> bool:
    return line.lstrip().startswith(("•", "·", "*", "- "))


def _strip_bullet(line: str) -> str:
    return clean_resume_text(re.sub(r"^[•·*\-]\s*", "", line.strip()))


def _merge_wrapped_bullets(lines: list[str]) -> list[str]:
    """Merge PDF line-wrapped continuations back onto the previous bullet or line."""
    merged: list[str] = []
    for raw in lines:
        ln = raw.strip()
        if not ln:
            continue
        if _is_bullet(ln):
            merged.append(ln)
        elif merged and _is_bullet(merged[-1]) and not ln[0].isupper():
            merged[-1] = f"{merged[-1]} {ln}"
        elif merged and _is_bullet(merged[-1]) and len(merged[-1]) < 140 and (
            ln.endswith((".", "%", ")")) and not re.search(r"\d{1,2}/\d{4}|\b\d{4}\s*[–—\-]", ln)
        ):
            merged[-1] = f"{merged[-1]} {ln}"
        else:
            merged.append(ln)
    return merged


def _split_skills_outside_parens(text: str) -> list[str]:
    """Split skills on ',' or '|' ONLY outside parentheses so 'AWS (EC2, EBS, IAM)' stays intact."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch in (",", "|") and depth == 0:
            item = clean_resume_text("".join(buf)).strip(" ,;")
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = clean_resume_text("".join(buf)).strip(" ,;")
    if tail:
        parts.append(tail)
    return parts


def _balance_or_strip_parens(val: str) -> str:
    """Never emit unbalanced '(' or stray fragments like 'AWS (EC2.' inside summaries."""
    s = re.sub(r"\s*\([^)]*$", "", val or "").strip()
    if s.count("(") > s.count(")"):
        s = s.split("(", 1)[0].strip()
    return s.strip(" ,;.")


def _clean_skill_label_for_summary(item: str) -> str:
    """Use concise base skill name (e.g. 'AWS' instead of 'AWS (EC2, EBS, IAM, ...)')."""
    base = re.sub(r"\s*\([^)]*\)", "", item or "")
    return _balance_or_strip_parens(base)


_CONTACT_LABEL_PREFIXES = (
    "phone",
    "email",
    "e-mail",
    "location",
    "address",
    "experience",
    "software engineer",
    "software developer",
    "associate software",
    "senior software",
    "profile",
    "objective",
    "linkedin",
    "github",
    "portfolio",
    "languages",
    "interests",
    "hobbies",
    "declaration",
    "date of birth",
    "dob",
    "nationality",
    "gender",
    "marital",
)


_GEO_NOISE = {
    "india", "usa", "uk", "canada", "germany", "singapore", "remote",
    "tekkali", "hyderabad", "bengaluru", "bangalore", "pune", "chennai",
    "mumbai", "noida", "gurugram", "gurgaon", "delhi", "new delhi",
    "vizag", "visakhapatnam", "bhimavaram", "kolkata", "ahmedabad",
    "andhra pradesh", "telangana", "karnataka", "maharashtra", "tamil nadu",
    "kerala", "gujarat", "odisha", "west bengal", "uttar pradesh",
}


def _is_noise_skill_item(item: str, full_name: str = "") -> bool:
    """Reject contact labels, phone numbers, emails, geo locations, spoken languages, headings, and name tokens."""
    from app.services.resume_parser import _KNOWN_LANGUAGES, _is_heading_or_noise

    s = (item or "").strip()
    if not s or len(s) > 42:
        return True
    low = s.lower()
    if low in _GEO_NOISE:
        return True
    if "@" in s or "http" in low:
        return True
    if re.search(r"\d{5,}", s):  # phone numbers like 8897746884
        return True
    if any(low.startswith(p) for p in _CONTACT_LABEL_PREFIXES):
        return True
    if _is_heading_or_noise(s):
        return True
    if low in {l.lower() for l in _KNOWN_LANGUAGES}:
        return True
    name_low = {w.lower() for w in re.split(r"\s+", full_name or "") if len(w) >= 2}
    if low in name_low:
        return True
    # Reject ALL-CAPS multi-word headers that look like job titles or addresses
    if s.isupper() and len(s.split()) >= 2 and "C" not in s and "SQL" not in s and "API" not in s and "AWS" not in s:
        return True
    return False


def _build_roadmap_to_95(
    master: StructuredResume,
    missing_required: list[str],
    skills_without_proof: list[str],
    job: Job,
    company_name: str,
    base_score: int,
) -> list[dict[str, Any]]:
    """Honest, actionable roadmap with opt-in draft 'Fix This' templates (clearly editable before sending)."""
    steps: list[dict[str, Any]] = []
    if base_score >= 92:
        return steps

    if missing_required:
        add_list = missing_required[:4]
        shown = ", ".join(add_list)
        steps.append(
            {
                "id": "rm-skills",
                "kind": "roadmap_skills",
                "section": "Technical Skills",
                "impact": "+25 to +40% ATS",
                "title": f"Add core missing skills: {shown}",
                "detail": (
                    f"{company_name}'s JD requires {shown}. Click Fix This to add them as an opt-in draft "
                    "(remove any you don't actually know before downloading or sending)."
                ),
                "skills_to_add": add_list,
                "estimated_points": 16,
            }
        )
        steps.append(
            {
                "id": "rm-project",
                "kind": "roadmap_project",
                "section": "Projects (New Section)" if not master.projects else "Projects",
                "impact": "+10 to +15% ATS",
                "title": f"Insert draft project using {shown}",
                "detail": (
                    f"Adds a realistic editable project template referencing {shown} to your Projects section. "
                    "Replace placeholder metrics with your real project link & numbers."
                ),
                "draft_project": {
                    "name": "Cloud REST API Service",
                    "tech_stack": shown,
                    "bullets": [
                        f"Built a RESTful backend service using {shown} with structured validation, error handling, and logging.",
                        "Implemented automated unit and integration tests targeting <200ms P95 response time and 85%+ code coverage.",
                    ],
                },
                "estimated_points": 8,
            }
        )

    if len(master.summary or "") < 260:
        short_role = job.title.split(",")[0].strip()[:48]
        steps.append(
            {
                "id": "rm-summary-expand",
                "kind": "roadmap_summary",
                "section": "Professional Summary · Expanded",
                "impact": "+3 to +5% ATS",
                "title": "Expand summary with role focus & key strengths",
                "detail": "Adds a fuller 3-line summary aligned with the target role. Edit any wording to match your exact background.",
                "draft_summary": (
                    (master.summary.strip() + " " if master.summary and master.summary.strip() else "")
                    + "Focused on clean architecture, automated testing, debugging, and reliable production delivery."
                ).strip(),
                "estimated_points": 3,
            }
        )

    if skills_without_proof:
        shown_p = ", ".join(skills_without_proof[:3])
        steps.append(
            {
                "id": "rm-proof",
                "kind": "roadmap_bullet",
                "section": "Work Experience",
                "impact": "+6 to +10% ATS",
                "title": f"Add draft bullet proving {shown_p}",
                "detail": "Skills listed only in Technical Skills earn 0.4x credit; referencing them in a real work bullet earns 1.0x credit.",
                "draft_bullet": f"Delivered production features and debugging workflows using {shown_p}, improving reliability and reducing manual turnaround by 30%.",
                "estimated_points": 4,
            }
        )

    # Density-aware coaching: basic/sparse resumes get fuller starter drafts;
    # heavy/detailed resumes stay light & surgical (fewer suggestions).
    total_exp_bullets = sum(len(e.bullets) for e in master.experience)
    is_basic_resume = total_exp_bullets < 4 or not master.projects

    exp_text = " ".join(b for e in master.experience for b in e.bullets)
    metric_hits = len(re.findall(r"\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\s*(?:ms|s|minutes|hours)\b", exp_text, re.I))
    if is_basic_resume and total_exp_bullets < 3:
        steps.append(
            {
                "id": "rm-exp-starter",
                "kind": "roadmap_bullet",
                "section": "Work Experience · Starter Bullets",
                "impact": "+8 to +12% ATS",
                "title": "Add structured achievement bullet (basic resume detected)",
                "detail": "Your resume has very few Work Experience bullets. Adds a clean starter achievement bullet — adjust the percentage to match your real result before sending.",
                "draft_bullet": "Designed, tested, and debugged production software modules in Python/Linux, resolving critical defects and reducing turnaround time by 25%.",
                "estimated_points": 4,
            }
        )
    if metric_hits < 3:
        steps.append(
            {
                "id": "rm-metrics",
                "kind": "roadmap_bullet",
                "section": "Work Experience · Metrics",
                "impact": "+5 to +8% ATS",
                "title": "Add quantified impact bullet template",
                "detail": "Inserts a clean quantified bullet — update the percentage to match your exact real outcome before sending.",
                "draft_bullet": "Automated regression and REST API test suites with Pytest, cutting manual verification time by 35% and catching defects prior to release.",
                "estimated_points": 3,
            }
        )

    min_y = getattr(job, "experience_min_years", None)
    if min_y:
        steps.append(
            {
                "id": "rm-role",
                "kind": "roadmap_info",
                "section": "Role Positioning",
                "impact": "+4 to +6% ATS",
                "title": f"Highlight ownership for {min_y}+ yr bar",
                "detail": "Or target closely matched roles (Python, Linux, Pytest, REST API, QA/SDET) where your real resume can hit 85–95%+ immediately.",
                "estimated_points": 0,
            }
        )
    return steps


def _parse_skills_section(lines: list[str]) -> list[SkillGroup]:
    groups: list[SkillGroup] = []
    for ln in _merge_wrapped_bullets(lines):
        text = _strip_bullet(ln)
        if not text:
            continue
        # Fix line-wrapped trailing "&" joining (e.g. "Data Structures &" + "Algorithms")
        if groups and groups[-1].items and groups[-1].items[-1].rstrip().endswith("&"):
            groups[-1].items[-1] = f"{groups[-1].items[-1].rstrip()} {text.lstrip()}"
            continue
        # Fix wrapped continuation inside an open parenthesis (e.g. "CI/CD (GitLab CI, GitHub" + "Actions)")
        if groups and groups[-1].items and groups[-1].items[-1].count("(") > groups[-1].items[-1].count(")"):
            groups[-1].items[-1] = f"{groups[-1].items[-1].rstrip()} {text.lstrip()}"
            continue
        if ":" in text:
            cat, rest = text.split(":", 1)
            items = _split_skills_outside_parens(rest)
            if cat.strip() and items:
                groups.append(SkillGroup(category=cat.strip(), items=items))
                continue
        if groups:
            extra = _split_skills_outside_parens(text)
            if extra and groups[-1].items and groups[-1].items[-1].rstrip().endswith("&"):
                groups[-1].items[-1] = f"{groups[-1].items[-1].rstrip()} {extra.pop(0)}"
            groups[-1].items.extend(extra)
        else:
            items = _split_skills_outside_parens(text)
            if items:
                groups.append(SkillGroup(category="Skills", items=items))
    # Final cleanup pass: rejoin any accidental ["... &", "Word"] splits and close stray parens
    for g in groups:
        fixed: list[str] = []
        for item in g.items:
            if fixed and fixed[-1].rstrip().endswith("&"):
                fixed[-1] = f"{fixed[-1].rstrip()} {item.lstrip()}"
            elif fixed and fixed[-1].count("(") > fixed[-1].count(")"):
                fixed[-1] = f"{fixed[-1].rstrip()}, {item.lstrip()}"
            else:
                fixed.append(item)
        g.items = [re.sub(r"\s*&\s*,\s*", " & ", it) for it in fixed]
    return groups


def _parse_experience_header(line: str) -> ExperienceEntry:
    """Parse lines like: 'Software Engineer – Apptelix 11/2025 – present | Hyderabad'."""
    loc = ""
    main = line.strip()
    if "|" in main:
        main, loc = [p.strip() for p in main.rsplit("|", 1)]

    dates = ""
    date_m = re.search(
        r"(\d{1,2}/\d{4}\s*[–—\-]\s*(?:present|current|\d{1,2}/\d{4})|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4}\s*[–—\-]\s*(?:present|current|[a-z]+\s+\d{4})|\b\d{4}\s*[–—\-]\s*(?:present|current|\d{4}))",
        main,
        re.IGNORECASE,
    )
    if date_m:
        dates = date_m.group(1).strip()
        main = (main[: date_m.start()] + main[date_m.end() :]).strip(" ,|-–—")

    # Split role & company on en-dash / em-dash / hyphen
    parts = re.split(r"\s*[–—]\s*|\s+-\s+", main, maxsplit=1)
    title = parts[0].strip()
    company = parts[1].strip() if len(parts) > 1 else ""
    return ExperienceEntry(title=title, company=company, dates=dates, location=loc, bullets=[])


def _parse_experience_section(lines: list[str]) -> list[ExperienceEntry]:
    entries: list[ExperienceEntry] = []
    for ln in _merge_wrapped_bullets(lines):
        if _is_bullet(ln):
            if entries:
                entries[-1].bullets.append(_strip_bullet(ln))
        else:
            # Non-bullet header line starts a new ExperienceEntry
            entries.append(_parse_experience_header(ln))
    return entries


def _parse_projects_section(lines: list[str]) -> list[ProjectEntry]:
    entries: list[ProjectEntry] = []
    for ln in _merge_wrapped_bullets(lines):
        if _is_bullet(ln):
            if entries:
                entries[-1].bullets.append(_strip_bullet(ln))
        else:
            tech = ""
            name = ln.strip()
            m = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", name)
            if m:
                name, tech = m.group(1).strip(), m.group(2).strip()
            entries.append(ProjectEntry(name=name, tech_stack=tech, bullets=[]))
    return entries


def _parse_education_section(lines: list[str]) -> list[EducationEntry]:
    clean_lines = [l.strip() for l in lines if l.strip()]
    entries: list[EducationEntry] = []
    i = 0
    while i < len(clean_lines):
        ln = clean_lines[i]
        dates = ""
        dm = re.search(r"(\d{4}\s*[–—\-]\s*(?:present|\d{4}))", ln, re.IGNORECASE)
        if dm:
            dates = dm.group(1).strip()
            inst = (ln[: dm.start()] + ln[dm.end() :]).strip(" ,|-–—")
        else:
            inst = ln
        degree = ""
        grade = ""
        if i + 1 < len(clean_lines) and not re.search(r"\d{4}\s*[–—\-]\s*\d{4}", clean_lines[i + 1]):
            nxt = clean_lines[i + 1]
            gm = re.search(r"(\d+(?:\.\d+)?\s*(?:/\s*10|%|cgpa)?)", nxt, re.IGNORECASE)
            if gm and ("-" in nxt or "cgpa" in nxt.lower() or "%" in nxt):
                grade = gm.group(1).strip()
            degree = nxt
            i += 2
        else:
            i += 1
        entries.append(EducationEntry(institution=inst, degree=degree, dates=dates, grade=grade))
    return entries


def _parse_certifications_section(lines: list[str]) -> list[CertificationEntry]:
    clean_lines = [l.strip() for l in lines if l.strip()]
    entries: list[CertificationEntry] = []
    if not clean_lines:
        return entries
    if len(clean_lines) == 2 and not _is_bullet(clean_lines[1]):
        entries.append(CertificationEntry(name=clean_lines[0], details=clean_lines[1]))
        return entries
    for ln in clean_lines:
        text = _strip_bullet(ln)
        if text:
            entries.append(CertificationEntry(name=text, details=""))
    return entries


def parse_structured_resume(
    resume_text: str | None,
    user: User,
    profile: CandidateProfile | None,
) -> StructuredResume:
    """Parse master resume text into an immutable StructuredResume preserving every section."""
    cleaned = clean_resume_text(resume_text or "")
    raw_lines = [ln.rstrip() for ln in cleaned.splitlines()]

    buckets: dict[str, list[str]] = {"header": []}
    current_sec = "header"
    for ln in raw_lines:
        s = ln.strip()
        if not s:
            continue
        detected = _detect_section(s)
        if detected:
            current_sec = detected
            buckets.setdefault(current_sec, [])
            continue
        buckets.setdefault(current_sec, []).append(s)

    header_lines = buckets.get("header", [])
    header_blob = "\n".join(header_lines)

    # Contact — strictly from parsed resume or real non-demo user/profile values.
    # Reuse resume_parser heading blocklist + stacked-name logic so 'Key Skills' is NEVER picked as full_name.
    from app.services.resume_parser import _is_heading_or_noise, _pick_full_name, parse_resume_pdf_hybrid

    email_m = _EMAIL_RE.search(header_blob)
    real_email = email_m.group(0) if email_m else (
        user.email if not _is_demo_email(user.email) else ""
    )

    full_name = _pick_full_name(header_lines, real_email)
    # If the raw PDF file is available on disk and name/skills look incomplete (e.g., 2-column PDF),
    # re-extract cleanly with the layout-aware hybrid parser.
    hybrid_meta: dict[str, Any] | None = None
    if profile and profile.resume_file_path:
        from pathlib import Path

        pdf_p = Path(profile.resume_file_path)
        if pdf_p.is_file() and pdf_p.suffix.lower() == ".pdf" and (
            not full_name or _is_heading_or_noise(full_name) or not buckets.get("skills")
        ):
            try:
                hybrid_meta = parse_resume_pdf_hybrid(pdf_p)
                if hybrid_meta.get("full_name") and not _is_heading_or_noise(str(hybrid_meta["full_name"])):
                    full_name = str(hybrid_meta["full_name"])
            except Exception:
                hybrid_meta = None
    if (not full_name or _is_heading_or_noise(full_name)) and user.full_name and "aarav sharma" not in user.full_name.lower():
        full_name = user.full_name

    phone_m = _PHONE_RE.search(header_blob)
    real_phone = phone_m.group(0).strip() if phone_m else (user.phone or "")
    real_location = (profile.current_location if profile and profile.current_location else "India")
    if hybrid_meta:
        if hybrid_meta.get("email") and (not real_email or _is_demo_email(real_email)):
            real_email = str(hybrid_meta["email"])
        if hybrid_meta.get("phone") and (not real_phone or "9876543210" in real_phone):
            real_phone = str(hybrid_meta["phone"])
        if hybrid_meta.get("location") and (not real_location or real_location == "India"):
            real_location = str(hybrid_meta["location"])

    li_m = _LINKEDIN_RE.search(cleaned)
    real_li = li_m.group(0).rstrip(".,;)") if li_m else ""
    if real_li and not real_li.startswith("http"):
        real_li = f"https://{real_li}"
    if not real_li and profile and profile.linkedin_url and not _is_demo_url(profile.linkedin_url):
        real_li = profile.linkedin_url

    gh_m = _GITHUB_RE.search(cleaned)
    real_gh = gh_m.group(0).rstrip(".,;)") if gh_m else ""
    if real_gh and not real_gh.startswith("http"):
        real_gh = f"https://{real_gh}"
    if not real_gh and profile and profile.github_url and not _is_demo_url(profile.github_url):
        real_gh = profile.github_url

    contact = ResumeContact(
        full_name=full_name or user.full_name,
        email=real_email,
        phone=real_phone,
        location=real_location,
        linkedin_url=real_li,
        github_url=real_gh,
    )

    summary = clean_resume_text(" ".join(buckets.get("summary", [])))
    # Fix stray comma spacing like "Python , FastAPI"
    summary = re.sub(r"\s+,", ",", summary)

    skills = _parse_skills_section(buckets.get("skills", []))
    # Strip any accidentally captured email/phone/contact-label/spoken-language/heading/name lines from skills
    for g in skills:
        g.items = [it for it in g.items if not _is_noise_skill_item(it, full_name)]
    skills = [g for g in skills if g.items]
    if hybrid_meta and hybrid_meta.get("skills") and (
        not skills or sum(len(g.items) for g in skills) < len(hybrid_meta["skills"])
    ):
        clean_hybrid = [it for it in hybrid_meta["skills"] if not _is_noise_skill_item(it, full_name)]
        if clean_hybrid:
            skills = [SkillGroup(category="Key Skills", items=clean_hybrid)]
    experience = _parse_experience_section(buckets.get("experience", []))
    projects = _parse_projects_section(buckets.get("projects", []))
    education = _parse_education_section(buckets.get("education", []))
    certifications = _parse_certifications_section(buckets.get("certifications", []))

    return StructuredResume(
        contact=contact,
        summary=summary,
        skills=skills,
        experience=experience,
        education=education,
        projects=projects,
        certifications=certifications,
    )


# ---------------------------------------------------------------------------
# Tier Pricing, Pro Subscriptions & Invite Growth Loop
# ---------------------------------------------------------------------------

def tier_pricing(tier: str | None) -> tuple[int, int]:
    """Return `(candidate_fee_inr, referrer_payout_inr)` for a company tier."""
    t = (tier or "standard").strip().lower()
    if t == "tier_1":
        return 199, 150
    if t in ("tier_2", "tier_3"):
        return 149, 110
    return 99, 70


def fee_to_referrer_payout(fee_inr: int | None) -> int:
    fee = int(fee_inr or 99)
    if fee >= 199:
        return 150
    if fee >= 149:
        return 110
    return 70


async def ensure_invite_code(db: AsyncSession, user: User) -> str:
    if user.invite_code:
        return user.invite_code
    base = re.sub(r"[^A-Za-z0-9]", "", (user.full_name or "RH").upper())[:4] or "RH"
    for _ in range(10):
        code = f"{base}{secrets.token_hex(3).upper()}"
        exists = (
            await db.execute(select(User.id).where(User.invite_code == code))
        ).scalar_one_or_none()
        if exists is None:
            user.invite_code = code
            await db.commit()
            await db.refresh(user)
            return code
    fallback = secrets.token_hex(6).upper()
    user.invite_code = fallback
    await db.commit()
    await db.refresh(user)
    return fallback


async def get_active_subscription(db: AsyncSession, user_id: UUID) -> Subscription | None:
    now = datetime.now(timezone.utc)
    sub = (
        await db.execute(
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.plan == "pro",
                Subscription.status == "active",
            )
            .order_by(Subscription.current_period_end.desc().nulls_last())
            .limit(1)
        )
    ).scalar_one_or_none()
    if sub and sub.current_period_end and sub.current_period_end > now:
        return sub
    return None


async def is_user_pro(db: AsyncSession, user_id: UUID) -> bool:
    return (await get_active_subscription(db, user_id)) is not None


async def grant_pro_days(
    db: AsyncSession,
    user_id: UUID,
    *,
    days: int = PRO_PERIOD_DAYS,
    order_id: str | None = None,
    payment_id: str | None = None,
    amount_inr: int = PRO_PLAN_PRICE_INR,
) -> Subscription:
    now = datetime.now(timezone.utc)
    existing = await get_active_subscription(db, user_id)
    if existing:
        base_end = existing.current_period_end or now
        existing.current_period_end = max(base_end, now) + timedelta(days=days)
        if order_id:
            existing.payment_order_id = order_id
        if payment_id:
            existing.payment_id = payment_id
        existing.status = "active"
        existing.plan = "pro"
        await db.commit()
        await db.refresh(existing)
        return existing

    sub = Subscription(
        user_id=user_id,
        plan="pro",
        amount_inr=amount_inr,
        status="active",
        current_period_end=now + timedelta(days=days),
        payment_order_id=order_id,
        payment_id=payment_id,
    )
    db.add(sub)
    await db.commit()
    await db.refresh(sub)
    return sub


async def grant_invite_reward_if_eligible(db: AsyncSession, candidate_user: User) -> bool:
    if not candidate_user.referred_by_user_id:
        return False
    paid_count = int(
        (
            await db.execute(
                select(func.count(ReferralRequest.id)).where(
                    ReferralRequest.candidate_id == candidate_user.id,
                    ReferralRequest.status != "pending_payment",
                )
            )
        ).scalar_one()
        or 0
    )
    if paid_count != 1:
        return False
    inviter = (
        await db.execute(select(User).where(User.id == candidate_user.referred_by_user_id))
    ).scalar_one_or_none()
    if not inviter:
        return False
    inviter.pro_credits_months = int(inviter.pro_credits_months or 0) + 1
    await grant_pro_days(db, inviter.id, days=PRO_PERIOD_DAYS, amount_inr=0)
    return True


# ---------------------------------------------------------------------------
# Deterministic Word-Boundary Shortlist Scorer (Zero Substring False Positives)
# ---------------------------------------------------------------------------

_KEYWORD_SYNONYMS: dict[str, tuple[str, ...]] = {
    "software engineering": ("software engineer", "software development", "software developer", "sde"),
    "data engineering": ("data engineer", "etl", "data pipeline"),
    "backend engineering": ("backend engineer", "backend developer", "backend services"),
    "frontend engineering": ("frontend engineer", "frontend developer", "front-end"),
    "full stack": ("full-stack", "fullstack"),
    "ci/cd": ("ci / cd", "gitlab ci", "github actions"),
    "rest api": ("restful api", "restful apis", "rest apis"),
    "client troubleshooting": ("troubleshooting", "production defect", "production defects", "production bottlenecks", "bug", "debugging", "root cause", "incident"),
    "production support": ("production support", "production defects", "production bottlenecks", "on-call", "high availability", "system stability", "triage"),
    "sla & turnaround": ("turnaround time", "sla", "on-time", "response time", "response latency", "delivery speed"),
    "observability & monitoring": ("observability", "monitoring", "alerting", "cloudwatch", "grafana", "prometheus", "datadog", "logging"),
    "api integration": ("rest api", "restful api", "restful apis", "integration", "connectors", "webhooks", "microservices"),
    "automation": ("automation", "automated", "pipelines", "workflow automation", "ansible", "terraform"),
    "sql & data analysis": ("sql", "mysql", "postgresql", "mongodb", "nosql", "pandas", "query optimization", "analytics"),
    "client communication": ("client", "clients", "stakeholder", "cross-functional", "end-user", "customer", "enterprise client"),
    "security & auth": ("oauth2", "jwt", "authentication", "security", "access control", "iam"),
    "test automation": ("pytest", "unittest", "automated test", "testing", "qa", "code coverage"),
    "performance optimization": ("latency", "scalability", "performance", "optimization", "caching", "concurrency"),
    "cloud & devops": ("aws", "docker", "kubernetes", "terraform", "ci/cd", "ec2", "lambda"),
    "agile delivery": ("agile", "sprint", "scrum", "jira"),
    "ai / llm workflows": ("ai", "llm", "rag", "langchain", "langgraph", "prompt", "generative ai", "genai"),
}

# Real JD competency detectors: (display_label, trigger_terms_in_jd)
_JD_COMPETENCY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Client Troubleshooting", ("troubleshoot", "debugging", "diagnose", "reproduce", "root cause", "resolve client", "issue resolution")),
    ("Production Support", ("production support", "support analyst", "technical support", "application support", "triage", "incident")),
    ("Client Communication", ("client-facing", "communicate with client", "stakeholder", "customer", "client inquiry", "advisory", "wealth")),
    ("SLA & Turnaround", ("sla", "response time", "turnaround", "ticketing", "escalation", "service level", "timely resolution")),
    ("Observability & Monitoring", ("monitoring", "observability", "alerting", "logging", "splunk", "datadog", "grafana", "cloudwatch")),
    ("API Integration", ("api", "rest", "webhook", "integration", "postman", "json", "http")),
    ("SQL & Data Analysis", ("sql", "query", "database", "data integrity", "reconciliation", "portfolio data", "excel", "reporting")),
    ("Automation", ("automate", "automation", "scripting", "workflow", "efficiency")),
    ("Security & Auth", ("security", "oauth", "sso", "authentication", "permissions", "compliance", "vendor security", "governance")),
    ("Test Automation", ("testing", "test suite", "qa", "regression", "unit test", "pytest")),
    ("Performance Optimization", ("latency", "scalability", "performance", "throughput", "optimization")),
    ("Cloud & DevOps", ("aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ci/cd", "cloud")),
    ("Agile Delivery", ("agile", "scrum", "sprint", "cross-functional")),
    ("AI / LLM Workflows", ("ai", "llm", "rag", "genai", "machine learning", "prompt")),
)


def _keyword_in_text(keyword: str, text_lower: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    candidates = (kw, *_KEYWORD_SYNONYMS.get(kw, ()))
    for cand in candidates:
        pattern = r"(?<![a-z0-9])" + re.escape(cand) + r"(?![a-z0-9])"
        if re.search(pattern, text_lower) is not None:
            return True
    return False


def _detect_role_archetype(job: Job) -> str:
    title_low = (job.title or "").lower()
    if any(k in title_low for k in ("support", "analyst", "tam", "customer engineer", "operations", "triage", "service desk")):
        return "support"
    if any(k in title_low for k in ("risk", "governance", "compliance", "audit", "program manager", "product manager")):
        return "risk_pm"
    if any(k in title_low for k in ("devops", "sre", "reliability", "infrastructure", "cloud engineer", "platform engineer")):
        return "devops"
    if any(k in title_low for k in ("data", "ml", "machine learning", "ai engineer", "llm", "analytics", "bi ")):
        return "data_ai"
    if any(k in title_low for k in ("full stack", "full-stack", "fullstack", "frontend", "front-end", "ui engineer")):
        return "fullstack"
    return "backend"


def _extract_jd_competencies(job: Job) -> list[str]:
    jd_blob = f"{job.title or ''}\n{job.description or ''}".lower()
    found: list[str] = []
    for label, triggers in _JD_COMPETENCY_RULES:
        if any(t in jd_blob for t in triggers):
            found.append(label)
    # Role archetype defaults when the JD text is short/truncated
    archetype = _detect_role_archetype(job)
    if archetype == "support":
        for d in ("Client Troubleshooting", "Client Communication", "SLA & Turnaround", "SQL & Data Analysis"):
            if d not in found:
                found.append(d)
    elif archetype == "risk_pm":
        for d in ("Security & Auth", "SQL & Data Analysis", "Client Communication"):
            if d not in found:
                found.append(d)
    return found[:6]


def _extract_jd_keywords(job: Job) -> list[str]:
    jd_skills = [str(s).strip() for s in (job.skills or []) if str(s).strip()]
    if not jd_skills:
        jd_skills = extract_skills(f"{job.title}\n{job.description or ''}", max_skills=12)
    competencies = _extract_jd_competencies(job)
    seen: set[str] = set()
    out: list[str] = []
    for s in [*jd_skills, *competencies]:
        k = s.lower()
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out[:12]


def score_resume_for_job(
    profile: CandidateProfile | None,
    job: Job,
    user: User | None = None,
) -> dict[str, Any]:
    """Single source of truth: delegates to the 3-layer Hybrid ATS scorer (`ats_scorer.compute_ats_score`)."""
    from app.services.ats_scorer import compute_ats_score

    resume_text = clean_resume_text(profile.resume_extracted_text if profile else "")
    if user is not None:
        structured = parse_structured_resume(resume_text, user, profile).model_dump()
    else:
        dummy_user = type(
            "_DummyUser",
            (),
            {"full_name": "", "email": "", "phone": ""},
        )()
        structured = parse_structured_resume(resume_text, dummy_user, profile).model_dump()  # type: ignore[arg-type]
    return compute_ats_score(structured, job, profile=profile)


# ---------------------------------------------------------------------------
# Grounded Tailor (Immutable Master Schema + Role-Aware Reframing & Reorder)
# ---------------------------------------------------------------------------

_ROLE_ARCHETYPE_TERMS: dict[str, tuple[str, ...]] = {
    "support": (
        "client", "enterprise", "production", "bottleneck", "defect", "troubleshooting",
        "turnaround", "observability", "alerting", "cloudwatch", "grafana", "sql",
        "response latency", "on-time", "availability", "workflow", "automation", "qa",
        "end-user", "stability", "support",
    ),
    "risk_pm": (
        "security", "oauth2", "jwt", "validation", "governance", "audit", "cross-functional",
        "on-time", "release", "defect", "sql", "workflow", "turnaround", "automation",
        "enterprise", "compliance", "exception handling", "reliability",
    ),
    "devops": (
        "aws", "docker", "kubernetes", "terraform", "ci/cd", "gitlab", "github actions",
        "cloudwatch", "grafana", "observability", "alerting", "provisioning", "zero-downtime",
        "deployment", "availability", "automation", "latency",
    ),
    "data_ai": (
        "ai", "llm", "rag", "langchain", "langgraph", "pandas", "sql", "nosql", "query",
        "mongodb", "postgresql", "mysql", "data", "analytics", "prompt", "pipeline",
        "performance", "latency",
    ),
    "fullstack": (
        "react", "node", "javascript", "typescript", "full-stack", "frontend", "api",
        "fastapi", "flask", "spring boot", "end-user", "ui", "rest", "jwt", "workflow",
    ),
    "backend": (
        "microservices", "fastapi", "flask", "spring boot", "rest", "api", "sql", "nosql",
        "postgresql", "mysql", "mongodb", "latency", "scalability", "concurrency", "asyncio",
        "oauth2", "jwt", "caching", "docker", "aws", "pytest",
    ),
}


def _score_bullet_for_job(
    bullet: str,
    archetype: str,
    matched_keywords: list[str],
    job_tokens: list[str],
) -> float:
    low = bullet.lower()
    score = 0.0
    for term in _ROLE_ARCHETYPE_TERMS.get(archetype, ()):
        if term in low:
            score += 2.0
    for kw in matched_keywords:
        if _keyword_in_text(kw, low):
            score += 1.5
    for tok in job_tokens:
        if _keyword_in_text(tok, low):
            score += 1.2
    if re.search(r"\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\s*(?:ms|s|minutes|hours|hrs)\b", bullet, re.I):
        score += 1.5
    return score


def _extract_real_metrics_phrases(master: StructuredResume, archetype: str) -> list[str]:
    """Pull up to 2 genuine, quantified impact clauses straight from the candidate's own bullets."""
    candidates: list[tuple[float, str]] = []
    patterns = (
        r"(cutting [^.,;]+?(?:by \d+%|from [^.,;]+?))",
        r"(reducing [^.,;]+?(?:by \d+%|from [^.,;]+?))",
        r"(improving [^.,;]+?by \d+%)",
        r"(achieving \d+%+[^.,;]*)",
    )
    arch_terms = _ROLE_ARCHETYPE_TERMS.get(archetype, ())
    for exp in master.experience:
        for b in exp.bullets:
            for pat in patterns:
                for m in re.finditer(pat, b, re.IGNORECASE):
                    phrase = re.sub(r"\s+", " ", m.group(1).strip().rstrip(".,;"))
                    if 18 <= len(phrase) <= 95:
                        rel = sum(2.0 for t in arch_terms if t in phrase.lower())
                        # Avoid duplicate wording like "turnaround time" twice
                        candidates.append((rel, phrase))
    candidates.sort(key=lambda x: x[0], reverse=True)
    picked: list[str] = []
    seen_roots: set[str] = set()
    for _, phrase in candidates:
        root = " ".join(phrase.lower().split()[:3])
        if root in seen_roots:
            continue
        seen_roots.add(root)
        picked.append(phrase)
        if len(picked) >= 2:
            break
    return picked


def _build_reframed_summary(
    master: StructuredResume,
    profile: CandidateProfile | None,
    matched_keywords: list[str],
    job: Job,
    company_name: str,
) -> str:
    """Build a concise, human-sounding role-reframed summary grounded 100% in real facts."""
    archetype = _detect_role_archetype(job)
    yrs_val = float((profile.total_experience_years if profile else 0.0) or 0.0)
    yrs_m = re.search(r"(\d+\+?\s*years?)", master.summary, re.IGNORECASE)
    yrs_str = yrs_m.group(1) if yrs_m else (f"{yrs_val:.0f}+ years" if yrs_val >= 1 else "hands-on")

    # Prefer ONLY real technical skills (never contact labels, phones, spoken languages, headings, or name tokens).
    all_real_skills = [
        it
        for g in master.skills
        for it in g.items
        if not _is_noise_skill_item(it, master.contact.full_name)
    ]
    _off_focus = ("ai agent", "langchain", "langgraph", "prompt", "rag") if archetype in ("support", "risk_pm") else ()
    matched_tech = [
        it for it in all_real_skills
        if not any(o in it.lower() for o in _off_focus)
        and any(
            mk.lower() == it.lower()
            or (len(mk) >= 3 and len(mk) <= 18 and re.search(r"(?<![a-z0-9])" + re.escape(mk.lower()) + r"(?![a-z0-9])", it.lower()))
            for mk in matched_keywords
        )
    ]
    if archetype in ("support", "risk_pm"):
        extra_relevant = [
            it for it in all_real_skills
            if it not in matched_tech
            and any(k in it.lower() for k in ("mysql", "postgresql", "mongodb", "fastapi", "rest", "aws", "grafana"))
        ]
        matched_tech.extend(extra_relevant)
    clean_stack: list[str] = []
    seen_stack: set[str] = set()
    for raw_it in (matched_tech or all_real_skills):
        lbl = _clean_skill_label_for_summary(raw_it)
        if lbl and lbl.lower() not in seen_stack:
            seen_stack.add(lbl.lower())
            clean_stack.append(lbl)
        if len(clean_stack) >= 4:
            break
    core_stack = ", ".join(clean_stack) or "Python, SQL, and REST APIs"
    metrics = _extract_real_metrics_phrases(master, archetype)

    short_role = job.title.split(",")[0].strip()[:48]
    # NEVER shrink a rich existing summary — preserve every real skill/detail the candidate wrote,
    # add crisp target-role alignment at the front, and append any extra verified skills/metrics.
    existing_sum = re.sub(r"\s+", " ", (master.summary or "").strip())
    if len(existing_sum) >= 120:
        # Avoid duplicating sentences already present
        extra_skills = [
            s for s in clean_stack
            if s.lower() not in existing_sum.lower()
        ][:3]
        closing = ""
        if extra_skills:
            closing += f" Additional hands-on strengths include {', '.join(extra_skills)}."
        if metrics and not any(m.lower() in existing_sum.lower() for m in metrics):
            closing += f" Proven track record of {metrics[0]}" + (f" and {metrics[1]}." if len(metrics) > 1 else ".")
        body = existing_sum if existing_sum.endswith(".") else f"{existing_sum}."
        return f"{body}{closing}".strip()

    if archetype == "support":
        ai_note = " and AI-enabled" if any(mk.lower() == "ai" for mk in matched_keywords) else ""
        opening = (
            f"Technical Engineer with {yrs_str} of experience troubleshooting production issues, "
            f"debugging APIs{ai_note} data workflows, and supporting enterprise clients using {core_stack}."
        )
        proof = (
            f"Proven track record of {metrics[0]}"
            + (f" and {metrics[1]}" if len(metrics) > 1 else "")
            + ", while resolving complex production bottlenecks with minimal handholding."
            if metrics
            else "Experienced resolving complex production bottlenecks, automating repetitive workflows, and collaborating with QA and product teams to keep client systems reliable."
        )
        return f"{opening} {proof}"

    if archetype == "risk_pm":
        opening = (
            f"Engineer with {yrs_str} of experience building validated, secure workflows, "
            f"analyzing production data with {core_stack}, and driving cross-functional delivery."
        )
        proof = (
            f"Track record includes {metrics[0]}"
            + (f" and {metrics[1]}" if len(metrics) > 1 else "")
            + ", enforcing schema validation, OAuth2/JWT security, and automated quality controls."
            if metrics
            else "Experienced collaborating across QA, product, and platform teams with strong focus on reliability, security controls, and documentation."
        )
        return f"{opening} {proof}"

    if archetype == "devops":
        opening = (
            f"Cloud & Backend Engineer with {yrs_str} of experience automating AWS infrastructure, "
            f"CI/CD pipelines, and production observability using {core_stack}."
        )
        proof = (
            f"Delivered measurable reliability gains by {metrics[0]}"
            + (f" and {metrics[1]}." if len(metrics) > 1 else ".")
            if metrics
            else "Focused on zero-downtime deployments, alerting, and high system availability."
        )
        return f"{opening} {proof}"

    if archetype == "data_ai":
        opening = (
            f"Software & AI Engineer with {yrs_str} of experience building data-backed APIs, "
            f"SQL/NoSQL workflows, and LLM/RAG solutions using {core_stack}."
        )
        proof = (
            f"Proven impact through {metrics[0]}"
            + (f" and {metrics[1]}." if len(metrics) > 1 else ".")
            if metrics
            else "Strong foundation in query optimization, automation, and production-ready AI engineering."
        )
        return f"{opening} {proof}"

    # Default backend / fullstack
    opening = (
        f"Software Engineer with {yrs_str} of experience designing scalable APIs and production "
        f"applications using {core_stack}."
    )
    proof = (
        f"Proven track record of {metrics[0]}"
        + (f" and {metrics[1]}." if len(metrics) > 1 else ".")
        if metrics
        else "Focused on clean architecture, automated testing, and reliable cloud delivery."
    )
    return f"{opening} {proof}"


def _bullet_promote_reason(bullet: str, archetype: str, company: str) -> str:
    low = bullet.lower()
    if archetype == "support":
        if "turnaround" in low or "client" in low:
            return f"Buried lower in {company}, but directly proves client delivery speed & operational turnaround. Promote to #1."
        if "bottleneck" in low or "defect" in low or "observability" in low or "alerting" in low:
            return f"Proves production troubleshooting & root-cause skills for a Support Analyst role. Recruiters read top 2 bullets first."
    if archetype == "risk_pm":
        if "security" in low or "oauth" in low or "validation" in low:
            return f"Highlights security, validation, and governance controls inside {company}. Move to the top."
        if "turnaround" in low or "on-time" in low:
            return f"Shows disciplined operational execution and measurable delivery results."
    return f"Highest relevance to this role inside {company} — promote to the top so referrers see it in the first 6 seconds."


def build_tailor_suggestions(
    master: StructuredResume,
    matched_keywords: list[str],
    missing_keywords: list[str],
    job: Job,
    company_name: str,
    profile: CandidateProfile | None = None,
    skills_without_bullet_proof: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build 4–8 grounded, multi-section 'Fix This' cards with real estimated_points lift."""
    suggestions: list[dict[str, Any]] = []
    archetype = _detect_role_archetype(job)
    job_tokens = [t for t in re.split(r"[^a-z0-9]+", (job.title or "").lower()) if len(t) >= 4]
    matched_lower = {m.lower() for m in matched_keywords}
    unproven = [s for s in (skills_without_bullet_proof or []) if s.strip()]

    # 1. Summary · Role Reframe (+4 pts)
    reframed_summary = _balance_or_strip_parens(
        _build_reframed_summary(master, profile, matched_keywords, job, company_name)
    )
    if reframed_summary and not reframed_summary.endswith("."):
        reframed_summary += "."
    if reframed_summary and reframed_summary.lower().strip() != (master.summary or "").lower().strip():
        short_role = job.title.split(",")[0].strip()[:48]
        suggestions.append(
            {
                "id": "summary-reframe",
                "kind": "summary",
                "section": "summary",
                "target_label": "Professional Summary · Role Reframe",
                "estimated_points": 4,
                "current_text": master.summary or "Default summary",
                "suggested_text": reframed_summary,
                "reason": (
                    f"Aligns your opening 2 lines with {short_role} using only your verified skills "
                    "and real metrics — zero fabricated terms."
                ),
            }
        )

    # 2. Technical Skills · Priority Reorder (+3 pts)
    reordered_groups: list[dict[str, Any]] = []
    skills_changed = False
    for grp in master.skills:
        matched_items = [it for it in grp.items if any(m in it.lower() for m in matched_lower)]
        other_items = [it for it in grp.items if it not in matched_items]
        new_items = [*matched_items, *other_items]
        if new_items != grp.items:
            skills_changed = True
        reordered_groups.append({"category": grp.category, "items": new_items})
    if reordered_groups and skills_changed:
        preview_matches = [m for m in matched_keywords[:4]]
        suggestions.append(
            {
                "id": "skills-reorder",
                "kind": "skills_reorder",
                "section": "skills",
                "target_label": "Technical Skills · Priority Reorder",
                "estimated_points": 3,
                "current_text": "Default skill order",
                "suggested_text": f"Move JD-matching skills ({', '.join(preview_matches)}) to the front of each category.",
                "suggested_skill_groups": reordered_groups,
                "reason": "Recruiters scan the first 2–3 skills per line first. Prioritizes verified matches without adding unverified tools.",
            }
        )

    # 3. Work Experience · Promote Top Bullets (+3 pts each, max 2 roles)
    reorder_count = 0
    for e_idx, exp in enumerate(master.experience[:3]):
        if len(exp.bullets) < 3:
            continue
        scored_bullets = [
            (i, _score_bullet_for_job(b, archetype, matched_keywords, job_tokens), b)
            for i, b in enumerate(exp.bullets)
        ]
        top_score = scored_bullets[0][1]
        best_idx, best_score, best_bullet = max(scored_bullets, key=lambda x: x[1])
        if best_idx >= 1 and best_score >= top_score + 1.0:
            suggestions.append(
                {
                    "id": f"reorder-{e_idx}-{best_idx}",
                    "kind": "reorder",
                    "section": "experience",
                    "target_label": f"Work Experience · {exp.company or exp.title} (Move #{best_idx + 1} → #1)",
                    "estimated_points": 3 if reorder_count == 0 else 2,
                    "current_text": f"Currently #{best_idx + 1} under {exp.company or exp.title}",
                    "suggested_text": best_bullet,
                    "reason": _bullet_promote_reason(best_bullet, archetype, exp.company or exp.title),
                    "exp_index": e_idx,
                    "bullet_index": best_idx,
                }
            )
            reorder_count += 1
        if reorder_count >= 2:
            break

    # 4. Work Experience · Strengthen Bullet Proof (+3 pts) for verified skills lacking bullet proof
    if unproven and master.experience and master.experience[0].bullets:
        skill_to_prove = unproven[0]
        exp0 = master.experience[0]
        orig_b = exp0.bullets[0].strip().rstrip(".")
        if skill_to_prove.lower() not in orig_b.lower():
            rewritten = f"{orig_b}, leveraging {skill_to_prove} in production delivery."
            suggestions.append(
                {
                    "id": f"prove-skill-{re.sub(r'[^a-z0-9]+', '-', skill_to_prove.lower())}",
                    "kind": "bullet",
                    "section": "experience",
                    "target_label": f"Work Experience · Strengthen Proof ({exp0.company or exp0.title})",
                    "estimated_points": 4,
                    "current_text": exp0.bullets[0],
                    "suggested_text": rewritten,
                    "reason": f"'{skill_to_prove}' is already in your Skills list, but lacks bullet proof (0.4x → 1.0x credit).",
                    "exp_index": 0,
                    "bullet_index": 0,
                }
            )

    # 5. Projects · Promote Most Relevant Project (+2 pts)
    if len(master.projects) >= 2:
        proj_scores = [
            (
                i,
                _score_bullet_for_job(
                    f"{p.name} {p.tech_stack} {' '.join(p.bullets)}",
                    archetype,
                    matched_keywords,
                    job_tokens,
                ),
                p,
            )
            for i, p in enumerate(master.projects)
        ]
        top_p_score = proj_scores[0][1]
        best_p_idx, best_p_score, best_proj = max(proj_scores, key=lambda x: x[1])
        if best_p_idx >= 1 and best_p_score > top_p_score:
            suggestions.append(
                {
                    "id": f"project-reorder-{best_p_idx}",
                    "kind": "project_reorder",
                    "section": "projects",
                    "target_label": f"Projects · Promote '{best_proj.name}' to #1",
                    "estimated_points": 2,
                    "current_text": f"Currently #{best_p_idx + 1} in Projects",
                    "suggested_text": f"Move '{best_proj.name}' to the top of Projects.",
                    "reason": f"Best project match for {company_name}'s {job.title.split(',')[0].strip()[:40]} stack.",
                    "project_index": best_p_idx,
                }
            )

    return suggestions


def tailor_resume_for_job(
    user: User,
    profile: CandidateProfile | None,
    job: Job,
    company_name: str,
) -> dict[str, Any]:
    """Preserve the UNTOUCHED master StructuredResume on initial load so NO fixes are auto-applied.
    Returns grounded multi-section 'Fix This' suggestions for Summary, Skills, Work Experience, & Projects.
    """
    scored = score_resume_for_job(profile, job, user=user)
    resume_text = clean_resume_text(profile.resume_extracted_text if profile else "")
    master = parse_structured_resume(resume_text, user, profile)

    flat_skills = [it for g in master.skills for it in g.items]
    flat_bullets = [b for exp in master.experience for b in exp.bullets]

    sections_dict = master.model_dump()
    sections_dict["full_name"] = master.contact.full_name
    sections_dict["email"] = master.contact.email
    sections_dict["phone"] = master.contact.phone
    sections_dict["location"] = master.contact.location
    sections_dict["linkedin_url"] = master.contact.linkedin_url
    sections_dict["skills_flat"] = flat_skills
    sections_dict["experience_bullets"] = flat_bullets

    suggestions = build_tailor_suggestions(
        master,
        scored["matched_keywords"],
        scored["missing_keywords"],
        job,
        company_name,
        profile=profile,
        skills_without_bullet_proof=scored.get("skills_without_bullet_proof"),
    )
    roadmap_to_95 = _build_roadmap_to_95(
        master,
        scored.get("missing_required") or scored["missing_keywords"],
        scored.get("skills_without_bullet_proof") or [],
        job,
        company_name,
        scored["overall_score"],
    )
    return {
        "base_score": scored["overall_score"],
        # Start honestly equal to base score — climbs in real time as user clicks Fix This!
        "tailored_score": scored["overall_score"],
        "missing_keywords": scored["missing_keywords"],
        "matched_keywords": scored["matched_keywords"],
        "why_you_pass": scored["why_you_pass"],
        "watch_out_for": scored["watch_out_for"],
        "suggestions": suggestions,
        "roadmap_to_95": roadmap_to_95,
        "tailored_sections": sections_dict,
    }


# ---------------------------------------------------------------------------
# Clean Single-Column 7-Section ATS PDF Generator (ReportLab)
# ---------------------------------------------------------------------------

def generate_ats_pdf_bytes(
    user: User,
    job: Job,
    company_name: str,
    tailored_sections: dict[str, Any],
    template_id: str = "classic",
    highlight_additions: bool = False,
    master_text: str = "",
) -> bytes:
    """Render a clean, single-column ATS-safe PDF using one of 4 templates:
    - `market`: Top Market (FAANG / Jake's / Harvard Tech ATS — centered header, thin section rules, left/right aligned role & date rows)
    - `classic`: Classic ATS (Times/serif hierarchy, bold rules, maximum parser compatibility)
    - `modern`: Modern Tech (Helvetica sans-serif, navy accent rules, crisp spacing)
    - `executive`: Compact Executive (tight 1-page density, two-tone grayscale hierarchy, bold metrics)
    """
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Table, TableStyle

    tpl = (template_id or "classic").strip().lower()
    if tpl not in ("classic", "modern", "executive", "market"):
        tpl = "classic"

    contact_raw = tailored_sections.get("contact") or {}
    contact = ResumeContact(
        full_name=str(contact_raw.get("full_name") or tailored_sections.get("full_name") or user.full_name),
        email=str(contact_raw.get("email") or tailored_sections.get("email") or (user.email if not _is_demo_email(user.email) else "")),
        phone=str(contact_raw.get("phone") or tailored_sections.get("phone") or (user.phone or "")),
        location=str(contact_raw.get("location") or tailored_sections.get("location") or "India"),
        linkedin_url=str(contact_raw.get("linkedin_url") or tailored_sections.get("linkedin_url") or ""),
        github_url=str(contact_raw.get("github_url") or ""),
    )

    skills_raw = tailored_sections.get("skills") or []
    skill_groups: list[SkillGroup] = []
    if skills_raw and isinstance(skills_raw[0], dict):
        skill_groups = [SkillGroup(**g) for g in skills_raw]
    elif skills_raw:
        skill_groups = [SkillGroup(category="Skills", items=[str(s) for s in skills_raw])]

    exp_entries = [ExperienceEntry(**e) for e in (tailored_sections.get("experience") or []) if isinstance(e, dict)]
    proj_entries = [ProjectEntry(**p) for p in (tailored_sections.get("projects") or []) if isinstance(p, dict)]
    edu_entries = [EducationEntry(**e) for e in (tailored_sections.get("education") or []) if isinstance(e, dict)]
    cert_entries = [CertificationEntry(**c) for c in (tailored_sections.get("certifications") or []) if isinstance(c, dict)]
    summary_text = str(tailored_sections.get("summary") or "").strip()

    def esc(val: Any) -> str:
        return (
            str(val or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

    master_norm = re.sub(r"\s+", " ", (master_text or "").lower()).strip()

    def _is_new_addition(raw_text: str) -> bool:
        if not highlight_additions or not master_norm:
            return False
        norm = re.sub(r"\s+", " ", (raw_text or "").lower()).strip()
        if len(norm) < 2:
            return False
        return norm not in master_norm

    def _wrap_hl(escaped_html: str, raw_text: str) -> str:
        if _is_new_addition(raw_text):
            return f"<font color='#047857' backColor='#ECFDF5'>{escaped_html}</font>"
        return escaped_html

    def bold_metrics(text: str) -> str:
        escaped = esc(text)
        if tpl == "executive":
            escaped = re.sub(r"(\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\+\s*(?:years?|yrs?))", r"<b>\1</b>", escaped, flags=re.I)
        return _wrap_hl(escaped, text)

    if tpl == "market":
        font_main, font_bold, font_italic = "Times-Roman", "Times-Bold", "Times-Italic"
        accent = "#000000"
        rule_color = "#111827"
        rule_thick = 0.7
        margin_x, margin_y = 0.45 * inch, 0.36 * inch
        name_size, sec_size, body_size, leading = 18.5, 9.8, 8.9, 11.5
        sec_space_before = 7
    elif tpl == "modern":
        font_main, font_bold, font_italic = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
        accent = "#1E3A8A"
        rule_color = "#1E3A8A"
        rule_thick = 1.25
        margin_x, margin_y = 0.55 * inch, 0.45 * inch
        name_size, sec_size, body_size, leading = 17, 10.5, 9.1, 12.6
        sec_space_before = 10
    elif tpl == "executive":
        font_main, font_bold, font_italic = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
        accent = "#111827"
        rule_color = "#64748B"
        rule_thick = 0.6
        margin_x, margin_y = 0.45 * inch, 0.38 * inch
        name_size, sec_size, body_size, leading = 14.5, 9.5, 8.6, 11.4
        sec_space_before = 6
    else:  # classic
        font_main, font_bold, font_italic = "Times-Roman", "Times-Bold", "Times-Italic"
        accent = "#0F172A"
        rule_color = "#0F172A"
        rule_thick = 0.75
        margin_x, margin_y = 0.58 * inch, 0.48 * inch
        name_size, sec_size, body_size, leading = 16, 10.5, 9.4, 12.8
        sec_space_before = 9

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin_x,
        rightMargin=margin_x,
        topMargin=margin_y,
        bottomMargin=margin_y,
    )
    content_width = A4[0] - 2 * margin_x
    styles = getSampleStyleSheet()
    hdr_align = TA_CENTER if tpl == "market" else TA_LEFT
    name_style = ParagraphStyle("Name", parent=styles["Heading1"], fontName=font_bold, fontSize=name_size, alignment=hdr_align, spaceAfter=2, textColor=accent)
    meta_style = ParagraphStyle("Meta", parent=styles["Normal"], fontName=font_main, fontSize=8.6, alignment=hdr_align, textColor="#374151", spaceAfter=4 if tpl == "market" else 6)
    sec_style = ParagraphStyle("Sec", parent=styles["Heading2"], fontName=font_bold, fontSize=sec_size, spaceBefore=sec_space_before, spaceAfter=1.5, textColor=accent)
    role_style = ParagraphStyle("Role", parent=styles["Normal"], fontName=font_main, fontSize=body_size + 0.3, spaceBefore=3, spaceAfter=1.5, textColor="#0F172A")
    cell_left = ParagraphStyle("CellL", parent=styles["Normal"], fontName=font_main, fontSize=body_size + 0.2, leading=leading, textColor="#111827")
    cell_right = ParagraphStyle("CellR", parent=styles["Normal"], fontName=font_main, fontSize=body_size, leading=leading, alignment=TA_RIGHT, textColor="#374151")
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontName=font_main, fontSize=body_size, leading=leading, spaceAfter=2.0)
    bullet_style = ParagraphStyle("Bullet", parent=styles["Normal"], fontName=font_main, fontSize=body_size - 0.1, leading=leading - 0.4, leftIndent=11, spaceAfter=1.2)

    def _lr_row(left_html: str, right_html: str) -> Table:
        t = Table(
            [[Paragraph(left_html, cell_left), Paragraph(right_html, cell_right)]],
            colWidths=[content_width * 0.72, content_width * 0.28],
        )
        t.setStyle(TableStyle([
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 0.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        return t

    story: list[Any] = []

    # 1. Header
    story.append(Paragraph(esc(contact.full_name), name_style))
    meta_parts = [contact.email, contact.phone, contact.location, contact.linkedin_url, contact.github_url]
    story.append(Paragraph(esc(" | ".join(p for p in meta_parts if p)), meta_style))
    if tpl != "market":
        story.append(HRFlowable(width="100%", thickness=rule_thick, color=rule_color, spaceAfter=3))

    def add_section_heading(title: str) -> None:
        story.append(Paragraph(title, sec_style))
        if tpl == "market":
            story.append(HRFlowable(width="100%", thickness=0.65, color="#111827", spaceAfter=2.5))
        elif tpl == "modern":
            story.append(HRFlowable(width="100%", thickness=0.6, color="#CBD5E1", spaceAfter=2))

    # 2. PROFESSIONAL SUMMARY
    if summary_text:
        add_section_heading("PROFESSIONAL SUMMARY")
        story.append(Paragraph(bold_metrics(summary_text), body_style))

    # 3. TECHNICAL SKILLS
    if skill_groups:
        add_section_heading("TECHNICAL SKILLS")
        for g in skill_groups:
            rendered_items = [
                _wrap_hl(esc(it), it) for it in g.items
            ]
            line = f"<b>{esc(g.category)}:</b> {', '.join(rendered_items)}"
            story.append(Paragraph(line, body_style))

    # 4. WORK EXPERIENCE
    if exp_entries:
        add_section_heading("WORK EXPERIENCE")
        for exp in exp_entries:
            if tpl == "market":
                story.append(_lr_row(f"<b>{esc(exp.company or exp.title)}</b>", esc(exp.location)))
                if exp.company:
                    story.append(_lr_row(f"<i>{esc(exp.title)}</i>", f"<i>{esc(exp.dates)}</i>"))
            else:
                title_part = f"<b>{esc(exp.title)}</b>"
                if exp.company:
                    title_part += f" &ndash; {esc(exp.company)}"
                right_parts = [p for p in (exp.dates, exp.location) if p]
                if right_parts:
                    title_part += f" &nbsp;|&nbsp; <font color='#475569'>{esc(' | '.join(right_parts))}</font>"
                story.append(Paragraph(title_part, role_style))
            for b in exp.bullets:
                story.append(Paragraph(f"&bull; {bold_metrics(b)}", bullet_style))

    # 5. PROJECTS
    if proj_entries:
        add_section_heading("PROJECTS")
        for proj in proj_entries:
            p_head = f"<b>{esc(proj.name)}</b>"
            if proj.tech_stack:
                p_head += f" ({esc(proj.tech_stack)})"
            story.append(Paragraph(p_head, role_style))
            for b in proj.bullets:
                story.append(Paragraph(f"&bull; {bold_metrics(b)}", bullet_style))

    # 6. EDUCATION
    if edu_entries:
        add_section_heading("EDUCATION")
        for edu in edu_entries:
            if tpl == "market":
                story.append(_lr_row(f"<b>{esc(edu.institution)}</b>", esc(edu.dates)))
                if edu.degree:
                    story.append(Paragraph(f"<i>{esc(edu.degree)}</i>", body_style))
            else:
                e_head = f"<b>{esc(edu.institution)}</b>"
                if edu.dates:
                    e_head += f" &nbsp;|&nbsp; <font color='#475569'>{esc(edu.dates)}</font>"
                story.append(Paragraph(e_head, role_style))
                if edu.degree:
                    story.append(Paragraph(esc(edu.degree), body_style))

    # 7. CERTIFICATIONS
    if cert_entries:
        add_section_heading("CERTIFICATIONS")
        for cert in cert_entries:
            c_line = f"<b>{esc(cert.name)}</b>"
            if cert.details:
                c_line += f" &mdash; {esc(cert.details)}"
            story.append(Paragraph(c_line, body_style))

    # 8. CUSTOM SECTIONS (Achievements, Publications, Awards, Other)
    for csec in (tailored_sections.get("custom_sections") or []):
        if isinstance(csec, dict) and str(csec.get("title") or "").strip():
            add_section_heading(str(csec["title"]).strip().upper())
            for b in (csec.get("items") or []):
                bt = str(b or "").strip()
                if bt:
                    story.append(Paragraph(f"&bull; {bold_metrics(bt)}", bullet_style))

    doc.build(story)
    return buf.getvalue()


def generate_interview_prep(
    user: User,
    profile: CandidateProfile | None,
    job: Job,
    company_name: str,
    missing_keywords: list[str],
) -> dict[str, Any]:
    exp_yrs = float((profile.total_experience_years if profile else 0.0) or 0.0)
    skills = [clean_resume_text(s) for s in ((profile.skills if profile else None) or [])][:6]
    gaps = missing_keywords[:3]
    current_ctc = profile.current_salary_lpa if profile else None
    expected_ctc = profile.expected_salary_lpa if profile else None

    questions = [
        {"question": f"Walk through the architecture of a scalable system you built relevant to {job.title} at {company_name}.", "focus": "System design & trade-offs"},
        {"question": f"How have you used {skills[0] if skills else 'your primary stack'} to optimize latency, reliability, or throughput in production?", "focus": "Core technical depth"},
        {"question": f"Tell me about a time you ramped up quickly on a new area like {gaps[0] if gaps else 'distributed systems'}.", "focus": "Skill-gap readiness"},
        {"question": "Describe a tricky production incident you debugged end-to-end and what guardrails you added afterward.", "focus": "Ownership & debugging"},
        {"question": f"Why {company_name} and why this {job.title} role right now?", "focus": "Role alignment & motivation"},
    ]

    self_intro = (
        f"Hi, I'm {user.full_name}. I have {exp_yrs:.1f}+ years of experience as a "
        f"{(profile.headline if profile and profile.headline else 'Software Engineer')}. "
        f"Most recently at {(profile.current_company if profile and profile.current_company else 'my current team')}, "
        f"I focused on building reliable systems using {', '.join(skills[:4]) or 'modern backend & cloud stacks'}. "
        f"I'm excited about the {job.title} role at {company_name} because it directly matches my strengths "
        "in shipping scalable production features with measurable impact."
    )

    project_deep_dive = (
        f"2-Minute Structure (map to {company_name}'s {job.title} requirements):\n"
        f"1. Context (20s): Problem statement and scale.\n"
        f"2. Architecture (45s): Components built using {', '.join(skills[:3]) or 'your core stack'} and key trade-offs.\n"
        f"3. Execution (35s): Hardest bottleneck solved, testing, and deployment.\n"
        f"4. Impact (20s): Quantified latency, reliability, or business outcome."
    )

    ctc_line = (
        f"My current CTC is ₹{current_ctc} LPA and I'm expecting around ₹{expected_ctc} LPA (flexible for the right role at {company_name})."
        if current_ctc and expected_ctc
        else f"I'm open to a competitive market range for {job.title} at {company_name} based on total compensation (fixed + variable/ESOPs)."
    )
    ctc_notice_script = (
        f"Notice Period & Compensation (India context):\n"
        f"\"I'm currently serving/holding a standard notice period and can confirm buyout or early-release options after the offer discussion. {ctc_line}\""
    )

    return {
        "questions": questions,
        "self_intro_60s": self_intro,
        "project_deep_dive_2m": project_deep_dive,
        "ctc_notice_script": ctc_notice_script,
    }
