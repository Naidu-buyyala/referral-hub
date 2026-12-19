import re
from dataclasses import dataclass

from app.db.models import CandidateProfile, Job

_ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Backend": ("backend", "server", "api", "microservices", "distributed", "sde", "software engineer"),
    "Frontend": ("frontend", "front-end", "ui", "react", "angular", "typescript", "web"),
    "Full Stack": ("full stack", "fullstack", "backend", "frontend", "react", "node"),
    "AI / ML": ("ai", "ml", "machine learning", "deep learning", "genai", "llm", "nlp", "scientist"),
    "Data Engineering & Analytics": ("data engineer", "analytics", "etl", "spark", "sql", "bi"),
    "DevOps & Cloud": ("devops", "sre", "cloud", "kubernetes", "infrastructure", "platform", "aws", "gcp", "azure"),
    "Mobile": ("mobile", "android", "ios", "swift", "kotlin", "flutter", "react native"),
    "Security": ("security", "cybersecurity", "infosec", "appsec", "iam", "devsecops"),
    "Product & Design": ("product manager", "program manager", "tpm", "ux", "design"),
    "QA / SDET": ("qa", "sdet", "test", "automation", "quality"),
    "Other": (),
}

_STOPWORDS = {
    "senior", "staff", "principal", "lead", "manager", "director", "engineer",
    "developer", "specialist", "associate", "analyst", "intern", "india", "and",
    "the", "for", "with", "ii", "iii", "i", "2", "3",
}


@dataclass(slots=True)
class MatchScoreResult:
    match_score: int
    matched_skills: list[str]
    missing_skills: list[str]
    summary_reason: str


def _contains_token(haystack: str, needle: str) -> bool:
    if not haystack or not needle:
        return False
    escaped = re.escape(needle.strip())
    if re.match(r"^[A-Za-z0-9_ ]+$", needle.strip()):
        return bool(re.search(rf"\b{escaped}\b", haystack, re.IGNORECASE))
    return needle.lower() in haystack.lower()


def compute_match_score(profile: CandidateProfile, job: Job) -> MatchScoreResult:
    """Compute a deterministic 0-100 match score between a CandidateProfile and a Job."""
    candidate_skills = [str(s).strip() for s in (profile.skills or []) if str(s).strip()]
    candidate_skills_lower = {s.lower() for s in candidate_skills}
    resume_text = profile.resume_extracted_text or ""
    headline_text = profile.headline or ""
    searchable_candidate = f"{headline_text}\n{resume_text}\n{profile.bio_pitch or ''}"

    job_skills = [str(s).strip() for s in (job.skills or []) if str(s).strip()]
    matched_skills: list[str] = []
    missing_skills: list[str] = []

    for j_skill in job_skills:
        j_low = j_skill.lower()
        if j_low in candidate_skills_lower or _contains_token(searchable_candidate, j_skill):
            matched_skills.append(j_skill)
        else:
            missing_skills.append(j_skill)

    # 1. Skill & Resume Overlap (65%)
    if job_skills:
        skill_ratio = len(matched_skills) / len(job_skills)
        skill_score = skill_ratio * 65.0
    else:
        # Fallback if portal did not yield structured skill tags
        overlap_count = sum(
            1 for cs in candidate_skills if _contains_token(job.title, cs)
        )
        skill_score = min(65.0, 38.0 + overlap_count * 12.0)

    # 2. Experience Alignment (20%)
    cand_exp = float(profile.total_experience_years or 0.0)
    exp_min = job.experience_min_years
    exp_max = job.experience_max_years

    if exp_min is None and exp_max is None:
        exp_score = 16.0
        exp_note = "experience flexible"
    else:
        low = float(exp_min) if exp_min is not None else 0.0
        high = float(exp_max) if exp_max is not None else None
        if cand_exp >= low and (high is None or cand_exp <= high):
            exp_score = 20.0
            exp_note = "experience fits target band"
        elif cand_exp < low:
            gap = low - cand_exp
            if gap <= 1.5:
                exp_score = 13.0
                exp_note = "slightly below target years"
            elif gap <= 3.0:
                exp_score = 7.0
                exp_note = "below target years"
            else:
                exp_score = 2.0
                exp_note = "significant experience gap"
        else:
            over = cand_exp - (high if high is not None else low)
            exp_score = 15.0 if over <= 3.0 else 10.0
            exp_note = "exceeds listed years"

    # 3. Role / Title Alignment (15%)
    role_hints = _ROLE_KEYWORDS.get(job.normalized_role, ())
    title_tokens = [
        tok
        for tok in re.findall(r"[a-zA-Z]{3,}", job.title.lower())
        if tok not in _STOPWORDS
    ]
    role_hits = sum(1 for hint in role_hints if _contains_token(searchable_candidate, hint))
    title_hits = sum(1 for tok in set(title_tokens) if _contains_token(searchable_candidate, tok))
    combined_role_signal = min(1.0, (role_hits * 0.35) + (title_hits * 0.25))
    role_score = combined_role_signal * 15.0

    total_score = int(round(max(0.0, min(100.0, skill_score + exp_score + role_score))))

    if job_skills:
        skill_summary = f"{len(matched_skills)}/{len(job_skills)} job skills matched"
    else:
        skill_summary = f"{len(candidate_skills)} profile skills evaluated"

    summary_reason = f"{skill_summary}; {exp_note}; role bucket: {job.normalized_role}."

    return MatchScoreResult(
        match_score=total_score,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        summary_reason=summary_reason,
    )
