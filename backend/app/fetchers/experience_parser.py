from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_EXP_RANGE_RE = re.compile(
    r"(?<!\d)(\d{1,2}(?:\.\d)?)\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_EXP_LABEL_RANGE_RE = re.compile(
    r"(?:years?\s+of\s+experience|experience\s+(?:required|needed|range)?|exp\.?)\s*[:\-–—]\s*(\d{1,2}(?:\.\d)?)\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d)?)\b",
    re.IGNORECASE,
)
_EXP_LABEL_MIN_RE = re.compile(
    r"(?:years?\s+of\s+experience|experience\s+required)\s*[:\-–—]\s*(?:min\.?|minimum\s+(?:of\s+)?|at\s+least\s+)?(\d{1,2})\s*(\+)?(?!\s*%)\b",
    re.IGNORECASE,
)
_EXP_OR_MORE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*\+?\s*(?:years?|yrs?)\s+or\s+more\b",
    re.IGNORECASE,
)
_EXP_MIN_RE = re.compile(
    r"(?:minimum\s+(?:of\s+)?|at\s+least\s+|min\.?\s+)(\d{1,2})\s*(\+)?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_EXP_CONTEXT_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*(\+)?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:(?:[a-z0-9,&/-]+\s+){0,6})experience\b",
    re.IGNORECASE,
)
_EXP_PLUS_RE = re.compile(
    r"(?<!\d)(\d{1,2})\+\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_NON_EXP_PLUS_PREFIX_RE = re.compile(
    r"(?:past|last|over\s+the\s+past|over\s+the\s+last|nearly|almost|established|founded|celebrating|history\s+of)\s*$",
    re.IGNORECASE,
)

_PREFERRED_SECTION_RE = re.compile(
    r"\b(?:preferred\s+qualifications?|nice\s+to\s+have|good\s+to\s+have|desired\s+(?:qualifications?|skills?)|bonus\s+(?:points?|qualifications?)|additional\s+qualifications?)\b",
    re.IGNORECASE,
)
_BASIC_SECTION_RE = re.compile(
    r"\b(?:basic\s+qualifications?|minimum\s+qualifications?|required\s+(?:qualifications?|experience|skills?)|what\s+you\s+bring|requirements)\b",
    re.IGNORECASE,
)

# Ordered from most specific/highest/entry seniority to general
_STAFF_PRINCIPAL_RE = re.compile(
    r"\b(?:staff|principal|distinguished|fellow|chief\s+architect|enterprise\s+architect|solutions?\s+architect|technical\s+architect|director|vp\b|vice\s+president|head\s+of|l6\b|l7\b|l8\b|smts\b|pmts\b)\b",
    re.IGNORECASE,
)
_MID_SENIOR_RE = re.compile(r"\bmid[\s-]?senior\b", re.IGNORECASE)
_SENIOR_RE = re.compile(
    r"(?<!mid-)(?<!mid\s)\b(?:senior|sr\.?|lead|tech\s+lead|team\s+lead|engineering\s+manager|manager|sde[\s-]?3|sde[\s-]?iii|engineer\s+iii|developer\s+iii|mts\s*3|l5\b|ic4\b|ic5\b)\b",
    re.IGNORECASE,
)
_MID_RE = re.compile(
    r"\b(?:mid[\s-]?level|sde[\s-]?2|sde[\s-]?ii|engineer\s+ii|developer\s+ii|mts\s*2|level\s+2|l4\b|ic3\b)\b",
    re.IGNORECASE,
)
_JUNIOR_RE = re.compile(
    r"\b(?:junior|jr\.?|associate|entry[\s-]?level|sde[\s-]?1|sde[\s-]?i|engineer\s+i|developer\s+i|mts\s*1|level\s+1|l3\b|ic1\b|ic2\b)\b",
    re.IGNORECASE,
)
_INTERN_RE = re.compile(
    r"\b(?:intern|internship|apprentice|university\s+talent|early\s+career|fresher|new\s+grad|graduate\s+(?:engineer|developer|analyst|trainee)|trainee)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SeniorityRule:
    level: str
    floor_years: int | None
    default_min: int | None
    default_max: int | None
    default_label: str | None


@dataclass(frozen=True, slots=True)
class ExperienceParseResult:
    min_experience_years: int | None
    max_experience_years: int | None
    experience_label: str | None
    seniority_level: str
    seniority_floor: int | None = None
    contradicted_floor: bool = False


def format_experience_label(min_years: int | None, max_years: int | None) -> str | None:
    """Format canonical experience label string from numeric bounds."""
    if min_years is None and max_years is None:
        return None
    if min_years is not None and max_years is not None:
        if min_years > max_years:
            return f"{min_years}+ yrs"
        return f"{min_years}-{max_years} yrs"
    if min_years is not None:
        return f"{min_years}+ yrs"
    return f"0-{max_years} yrs"


def _match_seniority_text(text: str) -> SeniorityRule | None:
    if not text:
        return None
    if _INTERN_RE.search(text):
        return SeniorityRule("Intern / Entry", floor_years=0, default_min=0, default_max=2, default_label="0-2 yrs")
    if _STAFF_PRINCIPAL_RE.search(text):
        return SeniorityRule("Staff / Principal", floor_years=8, default_min=8, default_max=None, default_label="8+ yrs")
    if _MID_SENIOR_RE.search(text):
        return SeniorityRule("Mid-Level", floor_years=2, default_min=2, default_max=5, default_label="2-5 yrs")
    if _SENIOR_RE.search(text):
        return SeniorityRule("Senior", floor_years=4, default_min=5, default_max=8, default_label="5-8 yrs")
    if _MID_RE.search(text):
        return SeniorityRule("Mid-Level", floor_years=2, default_min=2, default_max=5, default_label="2-5 yrs")
    if _JUNIOR_RE.search(text):
        return SeniorityRule("Junior", floor_years=0, default_min=0, default_max=2, default_label="0-2 yrs")
    return None


def detect_seniority_rule(
    title: str | None,
    raw_metadata: dict[str, Any] | str | None = None,
) -> SeniorityRule:
    """Infer seniority bucket from job title first, then optional metadata hint."""
    title_rule = _match_seniority_text((title or "").strip())
    if title_rule is not None:
        return title_rule

    meta_hint = ""
    if isinstance(raw_metadata, dict):
        meta_hint = " ".join(
            str(raw_metadata.get(k) or "")
            for k in ("seniority", "seniority_level", "level", "job_level", "experience_level")
        ).strip()

    meta_rule = _match_seniority_text(meta_hint)
    if meta_rule is not None:
        return meta_rule

    return SeniorityRule("Unspecified", floor_years=None, default_min=None, default_max=None, default_label=None)


def _infer_seniority_from_bounds(min_years: int | None) -> str:
    if min_years is None:
        return "Unspecified"
    if min_years <= 1:
        return "Junior"
    if min_years <= 4:
        return "Mid-Level"
    if min_years <= 7:
        return "Senior"
    return "Staff / Principal"


def split_basic_and_preferred_sections(description: str | None) -> tuple[str, str]:
    """Split a job description into `(basic_and_core_text, preferred_text)`.

    Numeric experience bounds are extracted strictly from Basic / Minimum
    Qualifications and role overview text—never from Preferred / Nice-to-Have
    sub-skills.
    """
    if not description:
        return "", ""

    pref_match = _PREFERRED_SECTION_RE.search(description)
    if not pref_match:
        return description, ""

    before_pref = description[: pref_match.start()].strip()
    after_pref = description[pref_match.start() :].strip()

    # If Preferred appears before Basic (rare ordering), preserve the Basic slice too
    basic_after = _BASIC_SECTION_RE.search(after_pref)
    if basic_after:
        before_pref = f"{before_pref}\n{after_pref[basic_after.start():]}".strip()
        after_pref = after_pref[: basic_after.start()].strip()

    return before_pref, after_pref


def _extract_numeric_bounds_from_text(text: str) -> tuple[int | None, int | None]:
    if not text:
        return None, None

    ranges: list[tuple[int, int]] = []
    for pattern in (_EXP_LABEL_RANGE_RE, _EXP_RANGE_RE):
        for m in pattern.finditer(text):
            low, high = int(float(m.group(1))), int(float(m.group(2)))
            if 0 <= low <= high <= 30:
                ranges.append((low, high))
        if ranges:
            return ranges[0]

    mins: list[int] = []
    for pattern in (_EXP_LABEL_MIN_RE, _EXP_OR_MORE_RE, _EXP_MIN_RE, _EXP_CONTEXT_RE):
        for m in pattern.finditer(text):
            yrs = int(m.group(1))
            if 0 < yrs <= 30:
                mins.append(yrs)
    if mins:
        return mins[0], None

    for m in _EXP_PLUS_RE.finditer(text):
        prefix = text[max(0, m.start() - 24) : m.start()]
        if _NON_EXP_PLUS_PREFIX_RE.search(prefix):
            continue
        yrs = int(m.group(1))
        if 0 < yrs <= 30:
            mins.append(yrs)
    if mins:
        return mins[0], None

    return None, None


def extract_experience_range(
    title: str | None = "",
    description: str | None = None,
    raw_metadata: dict[str, Any] | str | None = None,
) -> ExperienceParseResult:
    """Single source of truth for parsing experience bounds and seniority levels.

    Always trusts explicit numeric experience stated in structured metadata or
    the job posting text itself. Does NOT fabricate default year bands (such as
    `5-8 yrs`) or overwrite explicit posting requirements with title seniority
    floors when the official job posting says otherwise.
    """
    rule = detect_seniority_rule(title, raw_metadata)

    parsed_min: int | None = None
    parsed_max: int | None = None

    if isinstance(raw_metadata, str):
        parsed_min, parsed_max = _extract_numeric_bounds_from_text(raw_metadata)
    elif isinstance(raw_metadata, dict):
        raw_min = raw_metadata.get("experience_min_years", raw_metadata.get("min_experience_years", raw_metadata.get("min_years")))
        raw_max = raw_metadata.get("experience_max_years", raw_metadata.get("max_experience_years", raw_metadata.get("max_years")))
        if isinstance(raw_min, (int, float)) and 0 <= int(raw_min) <= 30:
            parsed_min = int(raw_min)
        if isinstance(raw_max, (int, float)) and 0 <= int(raw_max) <= 35:
            parsed_max = int(raw_max)
        if parsed_min is None:
            raw_str = " ".join(
                str(raw_metadata.get(k) or "")
                for k in ("experience_range", "raw_experience_text", "experience", "qualifications")
            ).strip()
            if raw_str:
                parsed_min, parsed_max = _extract_numeric_bounds_from_text(raw_str)

    if parsed_min is None:
        basic_description, _preferred_description = split_basic_and_preferred_sections(description)
        combined_text = " ".join(part for part in (title, basic_description) if part)
        parsed_min, parsed_max = _extract_numeric_bounds_from_text(combined_text)

    contradicted_floor = (
        rule.floor_years is not None
        and parsed_min is not None
        and parsed_min < rule.floor_years
    )

    seniority_level = rule.level if rule.level != "Unspecified" else _infer_seniority_from_bounds(parsed_min)
    label = format_experience_label(parsed_min, parsed_max)

    return ExperienceParseResult(
        min_experience_years=parsed_min,
        max_experience_years=parsed_max,
        experience_label=label,
        seniority_level=seniority_level,
        seniority_floor=rule.floor_years,
        contradicted_floor=contradicted_floor,
    )
