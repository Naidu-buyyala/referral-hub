"""Unified match scorer facade.

Delegates 100% of scoring to the single source of truth `ats_scorer.compute_ats_score`
so job cards, Resume Shortlist, job detail, checkout, and Resume Tailor always show the
exact same role-aware ATS percentage.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.db.models import CandidateProfile, Job, User


@dataclass(slots=True)
class MatchScoreResult:
    match_score: int
    matched_skills: list[str]
    missing_skills: list[str]
    summary_reason: str


def build_structured_resume_for_profile(
    profile: CandidateProfile | None,
    user: User | None = None,
) -> dict[str, Any]:
    """Parse a candidate's uploaded resume once for reuse across scoring loops."""
    from app.services.pro_service import clean_resume_text, parse_structured_resume

    resume_text = clean_resume_text(profile.resume_extracted_text if profile else "")
    if user is not None:
        return parse_structured_resume(resume_text, user, profile).model_dump()

    dummy_user = type(
        "_DummyUser",
        (),
        {"full_name": "", "email": "", "phone": ""},
    )()
    return parse_structured_resume(resume_text, dummy_user, profile).model_dump()  # type: ignore[arg-type]


def compute_match_score(
    profile: CandidateProfile,
    job: Job,
    *,
    user: User | None = None,
    structured_resume: dict[str, Any] | None = None,
    tailored_sections: dict[str, Any] | None = None,
) -> MatchScoreResult:
    """Compute the authoritative 0-100 match score via `ats_scorer.compute_ats_score`."""
    from app.services.ats_scorer import compute_ats_score

    if isinstance(tailored_sections, dict):
        sections = tailored_sections
    elif isinstance(structured_resume, dict):
        sections = structured_resume
    else:
        sections = build_structured_resume_for_profile(profile, user=user)

    res = compute_ats_score(sections, job, profile=profile)
    req_skills = (res.get("jd_requirements") or {}).get("required_skills") or []
    matched = list(res.get("matched_keywords") or [])
    missing = list(res.get("missing_required") or [])
    hard_gaps = list(res.get("hard_gaps") or [])

    if hard_gaps:
        reason = f"{res['fit_label']}: {hard_gaps[0]}"
    elif req_skills:
        reason = f"{res['fit_label']} — {len(matched)}/{len(req_skills)} required skills matched."
    else:
        reason = f"{res['fit_label']} based on resume alignment and experience."

    return MatchScoreResult(
        match_score=int(res["overall_score"]),
        matched_skills=matched,
        missing_skills=missing,
        summary_reason=reason,
    )
