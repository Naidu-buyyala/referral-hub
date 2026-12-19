"""AI & Multi-Template Third-Person Referrer Endorsement Pitch Generator."""
from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.db.models import CandidateProfile, Company, Job
from app.services.match_scorer import MatchScoreResult

logger = logging.getLogger(__name__)
settings = get_settings()

_ENDORSEMENT_ANGLES: tuple[tuple[str, str], ...] = (
    (
        "Impact & Execution",
        "Focus on production scale, system reliability, measurable impact, and shipping velocity.",
    ),
    (
        "Domain & Stack Alignment",
        "Focus on direct technical/operational overlap with the team's core stack and architecture.",
    ),
    (
        "Leadership & Ownership",
        "Focus on end-to-end ownership, cross-functional execution, mentoring, and production readiness.",
    ),
    (
        "Concise Executive Summary",
        "Write an ultra-crisp 2-sentence ATS note highlighting tenure, current company pedigree, and immediate interview readiness.",
    ),
)


class EndorsementPitchResult(BaseModel):
    endorsement_pitch: str
    matched_skills: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    source: Literal["ai", "template"] = "template"
    generated_via: str = "template"


class _GeminiPitchSchema(BaseModel):
    endorsement_pitch: str


def _normalize_compare(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def _build_template_variants(
    *,
    candidate_name: str,
    profile: CandidateProfile | None,
    job: Job,
    company: Company,
    matched_skills: list[str],
) -> list[str]:
    name = candidate_name.strip() or "Candidate"
    exp_years = float(profile.total_experience_years) if profile and profile.total_experience_years else 0.0
    if exp_years > 0:
        exp_str = f"{int(exp_years)}+ years" if exp_years.is_integer() else f"{exp_years:.1f}+ years"
    else:
        exp_str = "proven hands-on experience"

    ext_id = (job.external_job_id or "").strip()
    req_clause = f" (Req #{ext_id})" if ext_id and not ext_id.startswith("walkin-") else ""
    skills_list = matched_skills[:4] or (list(profile.skills or [])[:4] if profile else [])
    skills_phrase = ", ".join(skills_list) if skills_list else (job.normalized_role or "software engineering")
    lead_skill = skills_list[0] if skills_list else (job.normalized_role or "core engineering")

    headline = re.sub(r"\s+", " ", profile.headline).strip() if profile and profile.headline else ""
    cur_comp = profile.current_company.strip() if profile and profile.current_company else ""
    pedigree_clause = f" (currently at {cur_comp})" if cur_comp else ""
    headline_clause = f" Currently working as {headline}{pedigree_clause}." if headline else (
        f" Brings strong product engineering background from {cur_comp}." if cur_comp else ""
    )

    # 5 genuinely distinct 3rd-person ATS templates (varied openings, angles, and structure)
    return [
        # 1. Impact & Execution
        (
            f"Recommending {name} for {job.title} at {company.name}{req_clause} — "
            f"brings {exp_str} shipping high-reliability production systems with {skills_phrase}.{headline_clause} "
            f"Strong execution track record and ready to interview immediately."
        ),
        # 2. Domain & Stack Alignment
        (
            f"Strong technical fit for {company.name}'s {job.title}{req_clause}: {name} has {exp_str} "
            f"of direct hands-on depth across {skills_phrase}.{headline_clause} "
            f"Immediate overlap with the team's core stack and low onboarding ramp."
        ),
        # 3. Leadership & End-to-End Ownership
        (
            f"Endorsing {name}{pedigree_clause} for {job.title} at {company.name}{req_clause}. "
            f"With {exp_str} spanning architecture, {lead_skill}, and end-to-end delivery ({skills_phrase}), "
            f"{name.split()[0]} brings strong ownership and production readiness from day one."
        ),
        # 4. Concise Executive Summary
        (
            f"High-signal referral for {job.title}{req_clause}: {name} ({exp_str}{', ' + cur_comp if cur_comp else ''}) "
            f"aligns directly on {skills_phrase}. Proven builder ready to move straight into {company.name}'s interview loop."
        ),
        # 5. Pedigree & Problem-Solving Fit
        (
            f"Submitting {name} with high confidence for {company.name} — {job.title}{req_clause}. "
            f"{headline + ' bringing ' if headline else 'Brings '}{exp_str} solving complex engineering problems with {skills_phrase}, "
            f"making {name.split()[0]} an immediate value-add to the hiring team."
        ),
    ]


def _pick_template_pitch(
    *,
    variants: list[str],
    regenerate: bool,
    previous_pitch: str | None,
) -> str:
    prev_norm = _normalize_compare(previous_pitch)
    if not prev_norm and not regenerate:
        return variants[0]

    candidates = [v for v in variants if _normalize_compare(v) != prev_norm]
    if not candidates:
        candidates = variants

    # If previous pitch matches a known template index, advance cleanly + rotate; otherwise randomize
    for idx, v in enumerate(variants):
        if _normalize_compare(v) == prev_norm:
            return variants[(idx + 1) % len(variants)]

    return random.choice(candidates)


async def generate_referrer_endorsement_pitch(
    *,
    candidate_name: str,
    profile: CandidateProfile | None,
    job: Job,
    company: Company,
    match: MatchScoreResult,
    regenerate: bool = False,
    previous_pitch: str | None = None,
) -> EndorsementPitchResult:
    """Generate or vary a crisp 2-3 sentence third-person ATS endorsement pitch."""
    top_matched = list(match.matched_skills[:4])
    missing_keywords = list(match.missing_skills[:2])

    if not settings.gemini_api_key:
        logger.warning(
            "[ReferHub Pitch] GEMINI_API_KEY is empty; using multi-template ATS pitch generator (regenerate=%s).",
            regenerate,
        )
    else:
        try:
            from google import genai
            from google.genai import types

            angle_name, angle_guidance = random.choice(_ENDORSEMENT_ANGLES)
            exp_years = float(profile.total_experience_years) if profile else 0.0
            resume_excerpt = (profile.resume_extracted_text or "")[:1400] if profile else ""

            avoid_clause = ""
            if previous_pitch and previous_pitch.strip():
                avoid_clause = (
                    "- CRITICAL VARIATION RULE: Write a completely fresh endorsement note with different opening "
                    f"phrasing and sentence structure — do NOT repeat or paraphrase: {previous_pitch.strip()[:500]!r}\n"
                )

            prompt = (
                "Write a crisp 2-3 sentence THIRD-PERSON employee referral endorsement note that an internal employee "
                "can copy-paste directly into their company's ATS referral form (Workday/Greenhouse).\n"
                f"Selected Endorsement Angle — {angle_name}: {angle_guidance}\n"
                "Rules:\n"
                "- Write in 3rd person ('Recommending <Name>...', 'Endorsing <Name>...', 'Strong fit...'), NOT 1st person.\n"
                "- Mention concrete experience years, overlapping technical skills, and Req/Job ID if present.\n"
                "- Keep it under 65 words, confident, factual, zero fluff.\n"
                f"{avoid_clause}\n"
                f"Candidate Name: {candidate_name}\n"
                f"Experience Years: {exp_years}\n"
                f"Headline: {profile.headline if profile else ''}\n"
                f"Current Company: {profile.current_company if profile else ''}\n"
                f"Target Company: {company.name}\n"
                f"Target Role: {job.title} (Req #{job.external_job_id})\n"
                f"Overlapping Skills: {', '.join(top_matched)}\n"
                f"Resume Excerpt: {resume_excerpt}\n"
            )

            temp = 0.85 if regenerate else 0.25

            def _call() -> str | None:
                client = genai.Client(api_key=settings.gemini_api_key)
                resp = client.models.generate_content(
                    model=settings.gemini_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_GeminiPitchSchema,
                        temperature=temp,
                    ),
                )
                if not resp.text:
                    return None
                return _GeminiPitchSchema.model_validate_json(resp.text).endorsement_pitch.strip()

            ai_pitch = await asyncio.to_thread(_call)
            if (
                ai_pitch
                and len(ai_pitch) >= 20
                and _normalize_compare(ai_pitch) != _normalize_compare(previous_pitch)
            ):
                return EndorsementPitchResult(
                    endorsement_pitch=ai_pitch[:1200],
                    matched_skills=top_matched,
                    missing_keywords=missing_keywords,
                    source="ai",
                    generated_via="ai",
                )
        except Exception as exc:
            logger.warning("Gemini pitch generation failed (%s); falling back to multi-template mode.", exc)

    variants = _build_template_variants(
        candidate_name=candidate_name,
        profile=profile,
        job=job,
        company=company,
        matched_skills=top_matched,
    )
    chosen = _pick_template_pitch(
        variants=variants,
        regenerate=regenerate,
        previous_pitch=previous_pitch,
    )
    return EndorsementPitchResult(
        endorsement_pitch=chosen,
        matched_skills=top_matched,
        missing_keywords=missing_keywords,
        source="template",
        generated_via="template",
    )
