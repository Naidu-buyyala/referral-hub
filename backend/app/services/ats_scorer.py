"""3-Layer Hybrid ATS Scoring Engine (₹0/month, single source of truth).

Used identically by BOTH `/jobs/:id/tailor-resume` AND `/referrals/checkout` so
candidates never see conflicting scores.

Layer 1 — Cached Structured JD Parsing (`jobs.jd_requirements` JSONB)
Layer 2 — Context & Skill-Proof Scoring (100 pts total)
    - Required Must-Have Skills (40 pts): 1.0x Work Exp bullet, 0.75x Project, 0.4x Skills-only
    - Semantic Role & Responsibility Fit (25 pts): pure-Python TF-IDF cosine (unigrams + bigrams)
    - Experience & Recency Fit (15 pts)
    - Impact & Measurable Outcomes (10 pts)
    - ATS Readability & Completeness (10 pts)
Layer 3 — Honest Dealbreaker Caps
    - Role Family Mismatch -> cap at 55%
    - Missing 2+ Mandatory Skills -> cap at 74%
    - Large Experience Deficit (< 50% of min_years) -> cap at 68%
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import CandidateProfile, Job
from app.fetchers.utils import extract_skills

# ---------------------------------------------------------------------------
# Role Families & Synonyms
# ---------------------------------------------------------------------------

_ROLE_FAMILY_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("sales_ops", (
        "sales", "account executive", "business development", "bdr", "sdr",
        "ads ops", "ad ops", "revenue operations", "revops", "sales operations",
        "marketing manager", "growth marketer", "recruiter", "talent acquisition",
        "hr manager", "human resources", "customer success manager", "inside sales",
    )),
    ("product", (
        "product manager", "product owner", "group product manager", "apm",
        "associate product manager", "program manager", "project manager",
    )),
    ("qa", (
        "qa engineer", "quality assurance", "sdet", "test engineer", "automation tester",
        "performance tester", "quality engineer",
    )),
    ("devops", (
        "devops", "sre", "site reliability", "platform engineer", "cloud engineer",
        "infrastructure engineer", "kubernetes engineer", "release engineer",
    )),
    ("data", (
        "data engineer", "data scientist", "machine learning", "ml engineer",
        "ai engineer", "analytics engineer", "business intelligence", "bi analyst",
        "data analyst", "research scientist", "nlp engineer", "llm engineer",
    )),
    ("frontend", (
        "frontend", "front-end", "front end", "ui engineer", "react developer",
        "angular developer", "ios developer", "android developer", "mobile engineer",
    )),
    ("fullstack", (
        "full stack", "full-stack", "fullstack",
    )),
    ("backend", (
        "backend", "back-end", "back end", "api engineer", "distributed systems",
        "software engineer", "software developer", "sde", "python developer",
        "java developer", "go developer", "node.js developer", "systems engineer",
        "support engineer", "client support", "technical support", "application support",
    )),
)

# Engineering families that share a core technical track (less severe mismatch than sales_ops)
_TECH_FAMILIES = {"backend", "fullstack", "frontend", "data", "devops", "qa"}

_SKILL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "rest api": ("restful api", "restful apis", "rest apis", "restful", "rest"),
    "rest apis": ("restful api", "restful apis", "rest api", "restful"),
    "restful": ("rest api", "rest apis", "restful api", "restful apis"),
    "postgresql": ("postgres", "psql", "pg"),
    "postgres": ("postgresql", "psql"),
    "nosql": ("mongodb", "mongo", "dynamodb", "cassandra", "redis"),
    "mongodb": ("mongo", "nosql"),
    "ci/cd": ("ci / cd", "gitlab ci", "github actions", "jenkins", "circleci", "continuous integration"),
    "kubernetes": ("k8s",),
    "javascript": ("js", "ecmascript", "es6"),
    "typescript": ("ts",),
    "python": ("py", "python3"),
    "node.js": ("nodejs", "node js", "node"),
    "react": ("react.js", "reactjs"),
    "react.js": ("react", "reactjs"),
    "aws": ("amazon web services", "ec2", "s3", "lambda", "iam", "cloudwatch", "api gateway"),
    "gcp": ("google cloud", "bigquery"),
    "azure": ("microsoft azure",),
    "sql": ("mysql", "postgresql", "postgres", "sqlite", "sql server", "oracle sql", "tsql"),
    "docker": ("containerized", "containers", "dockerfile"),
    "terraform": ("iac", "infrastructure as code"),
    "microservices": ("microservice", "micro-services"),
    "oauth2": ("oauth", "jwt", "oidc", "sso"),
    "pytest": ("unittest", "automated test", "unit test"),
    "llm": ("large language model", "genai", "generative ai", "rag", "langchain", "langgraph"),
    "ai": ("ai agents", "ai-enabled", "genai", "generative ai", "llm", "machine learning"),
    "machine learning": ("ml", "deep learning", "scikit-learn", "pytorch", "tensorflow"),
    "go": ("golang",),
    "golang": ("go",),
    "c++": ("cpp",),
    "c#": ("csharp", ".net"),
    "software engineering": ("software engineer", "software developer", "sde", "software development"),
    "data engineering": ("data engineer", "etl", "data pipeline", "pipelines"),
    "analytics": ("pandas", "grafana", "cloudwatch", "metrics", "data processing", "observability"),
}

_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "had", "will", "would", "could", "should", "into", "over",
    "under", "about", "across", "their", "your", "our", "you", "they", "them",
    "who", "what", "when", "where", "which", "while", "been", "being", "more",
    "most", "other", "than", "then", "also", "such", "well", "work", "working",
    "experience", "years", "year", "role", "team", "company", "strong", "ability",
    "skills", "skill", "using", "based", "including", "within", "both", "ensure",
    "new", "all", "can", "may", "must", "etc", "per", "via", "like", "high",
    "good", "excellent", "great", "responsibilities", "requirements", "preferred",
    "qualifications", "minimum", "bonus", "plus", "nice", "required",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _term_in_text(term: str, text_lower: str) -> bool:
    """Word-boundary match supporting known engineering synonyms."""
    t = term.strip().lower()
    if not t:
        return False
    candidates = (t, *_SKILL_SYNONYMS.get(t, ()))
    for cand in candidates:
        c = cand.strip().lower()
        if not c:
            continue
        # Handle punctuation-heavy skills like C++, C#, CI/CD, Node.js
        pattern = r"(?<![a-z0-9])" + re.escape(c) + r"(?![a-z0-9])"
        if re.search(pattern, text_lower) is not None:
            return True
    return False


def _detect_role_family(title: str, description: str = "") -> str:
    t_low = (title or "").lower()
    # Title takes highest priority
    for fam, patterns in _ROLE_FAMILY_PATTERNS:
        if any(p in t_low for p in patterns):
            return fam
    # Fallback to opening of description
    d_low = (description or "")[:600].lower()
    for fam, patterns in _ROLE_FAMILY_PATTERNS:
        if any(p in d_low for p in patterns):
            return fam
    return "other"


def _detect_candidate_role_family(structured_resume: dict[str, Any], headline: str = "") -> str:
    exp_list = structured_resume.get("experience") or []
    recent_titles = " ".join(
        str(e.get("title") or "") for e in exp_list[:2] if isinstance(e, dict)
    )
    summary = str(structured_resume.get("summary") or "")[:300]
    probe = f"{headline} {recent_titles}".strip()
    if probe:
        fam = _detect_role_family(probe, summary)
        if fam != "other":
            return fam
    return _detect_role_family(summary)


def _split_jd_sections(description: str) -> tuple[str, str]:
    """Split JD text into `(required_section, preferred_section)` deterministically."""
    text = description or ""
    if not text.strip():
        return "", ""

    pref_markers = re.compile(
        r"(?:^|\n)\s*(?:#+\s*)?(?:preferred|nice to have|bonus|good to have|desired|plus)\s*(?:qualifications|skills|experience)?\s*:?",
        re.IGNORECASE,
    )
    m = pref_markers.search(text)
    if m:
        return text[: m.start()], text[m.start() :]
    return text, ""


def _parse_years_range(title: str, description: str, job: Job) -> tuple[float | None, float | None]:
    min_y: float | None = (
        float(job.experience_min_years)
        if getattr(job, "experience_min_years", None) is not None
        else None
    )
    max_y: float | None = (
        float(job.experience_max_years)
        if getattr(job, "experience_max_years", None) is not None
        else None
    )
    if min_y is not None:
        return min_y, max_y

    blob = f"{title}\n{description}"
    range_m = re.search(
        r"\b(\d{1,2})\s*(?:\+|plus)?\s*(?:to|-|–|—)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)\b",
        blob,
        re.IGNORECASE,
    )
    if range_m:
        lo, hi = float(range_m.group(1)), float(range_m.group(2))
        if 0 <= lo <= hi <= 25:
            return lo, hi

    single_m = re.search(
        r"\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:relevant\s+|hands-on\s+)?(?:experience|exp)\b",
        blob,
        re.IGNORECASE,
    )
    if single_m:
        lo = float(single_m.group(1))
        if 0 <= lo <= 20:
            return lo, None
    return min_y, max_y


def _dedupe_skills(skills: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in skills:
        clean = str(s or "").strip()
        if not clean or len(clean) > 40:
            continue
        k = clean.lower()
        if k not in seen:
            seen.add(k)
            out.append(clean)
    return out


# ---------------------------------------------------------------------------
# Layer 1 — Cached Structured JD Parsing (`jobs.jd_requirements`)
# ---------------------------------------------------------------------------

def parse_jd_requirements_deterministic(job: Job) -> dict[str, Any]:
    title = str(getattr(job, "title", "") or "")
    description = str(getattr(job, "description", "") or "")
    job_skills = [str(s).strip() for s in (getattr(job, "skills", None) or []) if str(s).strip()]

    role_family = _detect_role_family(title, description)
    min_y, max_y = _parse_years_range(title, description, job)
    req_text, pref_text = _split_jd_sections(description)

    pref_skills = _dedupe_skills(extract_skills(pref_text, max_skills=10)) if pref_text else []
    pref_lower = {s.lower() for s in pref_skills}

    req_extracted = _dedupe_skills(extract_skills(f"{title}\n{req_text}", max_skills=14))
    required_skills = _dedupe_skills(
        [s for s in [*job_skills, *req_extracted] if s.lower() not in pref_lower]
    )[:12]

    # Guard: if a skill ended up in both, prefer required
    req_lower = {s.lower() for s in required_skills}
    preferred_skills = [s for s in pref_skills if s.lower() not in req_lower][:8]

    return {
        "role_family": role_family,
        "required_skills": required_skills,
        "preferred_skills": preferred_skills,
        "min_years": min_y,
        "max_years": max_y,
        "source": "deterministic",
    }


def parse_jd_requirements(job: Job) -> dict[str, Any]:
    """Return cached `job.jd_requirements` if valid, otherwise parse deterministically."""
    cached = getattr(job, "jd_requirements", None)
    if isinstance(cached, dict) and cached.get("role_family") and isinstance(cached.get("required_skills"), list):
        return cached
    return parse_jd_requirements_deterministic(job)


async def ensure_jd_requirements_cached(db: AsyncSession | None, job: Job) -> dict[str, Any]:
    """Parse once per job (Gemini free tier when configured, else regex) and cache in PostgreSQL."""
    cached = getattr(job, "jd_requirements", None)
    if isinstance(cached, dict) and cached.get("role_family") and isinstance(cached.get("required_skills"), list):
        return cached

    parsed = parse_jd_requirements_deterministic(job)

    settings = get_settings()
    desc = (getattr(job, "description", "") or "").strip()
    if settings.gemini_api_key and len(desc) >= 80:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=settings.gemini_api_key)
            prompt = (
                "Extract structured requirements from this job posting. Return ONLY JSON.\n"
                f"Title: {job.title}\n"
                f"Description:\n{desc[:3500]}\n\n"
                'Schema: {"role_family": "backend|fullstack|frontend|data|devops|qa|sales_ops|product|other", '
                '"required_skills": ["..."], "preferred_skills": ["..."], "min_years": number|null, "max_years": number|null}'
            )
            resp = client.models.generate_content(
                model=settings.gemini_model or "gemini-2.0-flash",
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.0),
            )
            m = re.search(r"\{.*\}", (getattr(resp, "text", None) or ""), re.S)
            if m:
                data = json.loads(m.group(0))
                rf = str(data.get("role_family") or parsed["role_family"]).strip().lower()
                if rf not in {
                    "backend", "fullstack", "frontend", "data", "devops", "qa",
                    "sales_ops", "product", "other",
                }:
                    rf = parsed["role_family"]
                req_s = _dedupe_skills(list(data.get("required_skills") or []))[:12]
                pref_s = _dedupe_skills(list(data.get("preferred_skills") or []))[:8]
                parsed = {
                    "role_family": rf,
                    "required_skills": req_s or parsed["required_skills"],
                    "preferred_skills": pref_s or parsed["preferred_skills"],
                    "min_years": data.get("min_years") if isinstance(data.get("min_years"), (int, float)) else parsed["min_years"],
                    "max_years": data.get("max_years") if isinstance(data.get("max_years"), (int, float)) else parsed["max_years"],
                    "source": "gemini",
                }
        except Exception:
            pass

    if db is not None and hasattr(job, "jd_requirements"):
        try:
            job.jd_requirements = parsed
            await db.commit()
        except Exception:
            await db.rollback()
    return parsed


# ---------------------------------------------------------------------------
# Layer 2 — Pure-Python TF-IDF Cosine Similarity (₹0, <2ms)
# ---------------------------------------------------------------------------

def _light_stem(tok: str) -> str:
    """Tiny suffix normalizer so 'testing'/'tested'/'tests' and 'services'/'service' match cleanly."""
    t = tok.strip().lower()
    if len(t) <= 4:
        return t
    for suf in ("ization", "ation", "ment", "ness", "ing", "ies", "ed", "es", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            if suf == "ies":
                return t[:-3] + "y"
            return t[: -len(suf)]
    return t


def _tokenize_for_tfidf(text: str) -> list[str]:
    low = re.sub(r"[^a-z0-9+/.-]+", " ", (text or "").lower())
    unigrams = [
        _light_stem(tok)
        for tok in low.split()
        if len(tok) >= 2 and tok not in _STOP_WORDS and not tok.isdigit()
    ]
    bigrams = [f"{unigrams[i]}_{unigrams[i + 1]}" for i in range(len(unigrams) - 1)]
    return unigrams + bigrams


def _tfidf_cosine_similarity(doc_a: str, doc_b: str) -> float:
    """Sublinear TF cosine similarity with unigram + bigram overlap (no inverted 2-doc IDF penalty!)."""
    toks_a = _tokenize_for_tfidf(doc_a)
    toks_b = _tokenize_for_tfidf(doc_b)
    if not toks_a or not toks_b:
        return 0.0

    # Separate unigrams and bigrams so shared bigrams boost without drowning out unigrams
    tf_a = Counter(t for t in toks_a if "_" not in t)
    tf_b = Counter(t for t in toks_b if "_" not in t)
    if not tf_a or not tf_b:
        return 0.0

    def _cos(ca: Counter[str], cb: Counter[str]) -> float:
        dot = sum((1.0 + math.log(ca[t])) * (1.0 + math.log(cb[t])) for t in ca if t in cb)
        na = math.sqrt(sum((1.0 + math.log(v)) ** 2 for v in ca.values()))
        nb = math.sqrt(sum((1.0 + math.log(v)) ** 2 for v in cb.values()))
        return (dot / (na * nb)) if (na > 0 and nb > 0) else 0.0

    uni_cos = _cos(tf_a, tf_b)
    bg_a = Counter(t for t in toks_a if "_" in t)
    bg_b = Counter(t for t in toks_b if "_" in t)
    bg_cos = _cos(bg_a, bg_b) if (bg_a and bg_b) else 0.0
    # Weighted blend: unigram accuracy + bigram phrase bonus
    return min(1.0, uni_cos * 0.85 + bg_cos * 0.35)


# ---------------------------------------------------------------------------
# Layer 2 + Layer 3 — Single Source of Truth `compute_ats_score`
# ---------------------------------------------------------------------------

def _extract_section_corpora(structured_resume: dict[str, Any]) -> tuple[str, str, str, str]:
    """Return `(summary_text, exp_bullets_text, projects_text, skills_only_text)`."""
    summary_text = str(structured_resume.get("summary") or "")

    exp_bullets: list[str] = []
    for e in (structured_resume.get("experience") or []):
        if isinstance(e, dict):
            exp_bullets.append(str(e.get("title") or ""))
            exp_bullets.extend(str(b) for b in (e.get("bullets") or []))
    if not exp_bullets:
        exp_bullets = [str(b) for b in (structured_resume.get("experience_bullets") or [])]
    exp_text = "\n".join(exp_bullets)

    proj_lines: list[str] = []
    for p in (structured_resume.get("projects") or []):
        if isinstance(p, dict):
            proj_lines.append(str(p.get("name") or ""))
            proj_lines.append(str(p.get("tech_stack") or ""))
            proj_lines.extend(str(b) for b in (p.get("bullets") or []))
    proj_text = "\n".join(proj_lines)

    skill_items: list[str] = []
    raw_skills = structured_resume.get("skills") or []
    for item in raw_skills:
        if isinstance(item, dict):
            skill_items.extend(str(s) for s in (item.get("items") or []))
        else:
            skill_items.append(str(item))
    if not skill_items:
        skill_items = [str(s) for s in (structured_resume.get("skills_flat") or [])]
    skills_text = ", ".join(skill_items)

    return summary_text, exp_text, proj_text, skills_text


def compute_ats_score(
    structured_resume: dict[str, Any],
    job: Job,
    *,
    profile: CandidateProfile | None = None,
    candidate_years: float | None = None,
    headline: str | None = None,
) -> dict[str, Any]:
    """Compute the authoritative 3-layer Hybrid ATS score (0–100)."""
    jd_req = parse_jd_requirements(job)
    req_skills: list[str] = jd_req.get("required_skills") or []
    pref_skills: list[str] = jd_req.get("preferred_skills") or []
    jd_family: str = str(jd_req.get("role_family") or "other")
    min_years: float | None = jd_req.get("min_years")
    max_years: float | None = jd_req.get("max_years")

    summary_text, exp_text, proj_text, skills_text = _extract_section_corpora(structured_resume)
    exp_low = exp_text.lower()
    proj_low = proj_text.lower()
    skills_low = skills_text.lower()
    summary_low = summary_text.lower()
    full_resume_text = "\n".join([summary_text, exp_text, proj_text, skills_text]).strip()

    # 1. Required Must-Have Skills (40 pts) with Proof-of-Use weighting
    matched_with_proof: list[str] = []
    skills_without_bullet_proof: list[str] = []
    missing_required: list[str] = []
    missing_preferred: list[str] = []

    weighted_sum = 0.0
    for kw in req_skills:
        if _term_in_text(kw, exp_low):
            weighted_sum += 1.0
            matched_with_proof.append(kw)
        elif _term_in_text(kw, proj_low):
            has_proj_metrics = bool(re.search(r"\b\d+(?:\.\d+)?%|\b\d+\s*(?:ms|s|rps|users)\b", proj_text, re.I))
            weighted_sum += 0.85 if has_proj_metrics else 0.75
            matched_with_proof.append(kw)
        elif _term_in_text(kw, skills_low) or _term_in_text(kw, summary_low):
            weighted_sum += 0.4
            skills_without_bullet_proof.append(kw)
        else:
            missing_required.append(kw)

    pref_hits = 0
    for kw in pref_skills:
        if (
            _term_in_text(kw, exp_low)
            or _term_in_text(kw, proj_low)
            or _term_in_text(kw, skills_low)
            or _term_in_text(kw, summary_low)
        ):
            pref_hits += 1
        else:
            missing_preferred.append(kw)

    if req_skills:
        req_ratio = weighted_sum / len(req_skills)
        # 36 pts for required skills + up to 4 pts bonus for preferred skills
        pref_bonus = (4.0 * pref_hits / len(pref_skills)) if pref_skills else 4.0 * req_ratio
        req_score = round(min(40.0, 36.0 * req_ratio + pref_bonus))
    else:
        req_score = 30 if full_resume_text else 0

    # 2. Semantic Role & Responsibility Fit (25 pts)
    jd_doc = f"{getattr(job, 'title', '') or ''}\n{getattr(job, 'description', '') or ''}"
    cand_doc = f"{headline or (profile.headline if profile else '') or ''}\n{summary_text}\n{exp_text[:2500]}\n{proj_text[:1000]}"
    cosine = _tfidf_cosine_similarity(cand_doc, jd_doc)
    # Calibrated on stem-normalized unigram+bigram cosine: ~0.05 (mismatch) to ~0.34 (strong fit)
    semantic_fit = round(min(25.0, max(1.0, (cosine / 0.30) * 25.0))) if full_resume_text else 0

    # 3. Experience & Recency Fit (15 pts)
    eff_years = (
        float(candidate_years)
        if candidate_years is not None
        else float((profile.total_experience_years if profile else 0.0) or 0.0)
    )
    if min_years is None:
        exp_pts = 12 if eff_years >= 1 else 9
    elif eff_years >= min_years:
        if max_years is not None and eff_years > max_years + 3:
            exp_pts = 11  # slightly overqualified
        else:
            exp_pts = 12
    elif eff_years >= 0.75 * min_years:
        exp_pts = 9
    elif eff_years >= 0.5 * min_years:
        exp_pts = 6
    else:
        exp_pts = 3

    eff_headline = headline or (profile.headline if profile else "") or ""
    cand_family = _detect_candidate_role_family(structured_resume, eff_headline)
    recency_bonus = 3 if (cand_family == jd_family or jd_family == "other") else (
        2 if (cand_family in _TECH_FAMILIES and jd_family in _TECH_FAMILIES) else 0
    )
    experience_score = min(15, exp_pts + recency_bonus)

    # 4. Impact & Measurable Outcomes (10 pts)
    metric_hits = len(
        re.findall(
            r"\b\d+(?:\.\d+)?%|\b\d+x\b|\b\d+\s*(?:ms|s|minutes|mins|hours|hrs|users|req|rps|lpa|k|m)\b",
            exp_text + "\n" + proj_text,
            re.IGNORECASE,
        )
    )
    impact_score = min(10, 2 + metric_hits * 2) if (exp_text or proj_text) else (2 if metric_hits else 0)

    # 5. ATS Readability & Completeness (10 pts)
    contact = structured_resume.get("contact") or {}
    fmt_score = 0
    if contact.get("email") or structured_resume.get("email"):
        fmt_score += 2
    if summary_text.strip():
        fmt_score += 2
    if skills_text.strip():
        fmt_score += 2
    if exp_text.strip():
        fmt_score += 2
    if (structured_resume.get("education") or []) and (
        structured_resume.get("projects") or [] or structured_resume.get("certifications") or []
    ):
        fmt_score += 2
    elif structured_resume.get("education") or []:
        fmt_score += 1
    formatting_score = min(10, fmt_score)

    raw_total = max(0, min(100, req_score + semantic_fit + experience_score + impact_score + formatting_score))

    # ------------------------------------------------------------------
    # Layer 3 — Strict Skill-Overlap Reality Check & Dealbreaker Caps
    # ------------------------------------------------------------------
    cap_applied: str | None = None
    hard_gaps: list[str] = []
    capped_total = raw_total
    required_overlap_ratio = (
        (len(matched_with_proof) + len(skills_without_bullet_proof)) / len(req_skills)
        if req_skills
        else 0.0
    )

    # Strict mathematical caps based on actual required skill overlap (zero false 92% matches!)
    if req_skills:
        if required_overlap_ratio == 0.0:
            if capped_total > 35:
                capped_total = 35
            cap_applied = "Low Match — Missing core required skills."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.30:
            if capped_total > 49:
                capped_total = 49
            cap_applied = f"Weak Match — Only {len(matched_with_proof) + len(skills_without_bullet_proof)}/{len(req_skills)} required skills matched."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.50:
            if capped_total > 64:
                capped_total = 64
            cap_applied = f"Partial Match — {len(matched_with_proof) + len(skills_without_bullet_proof)}/{len(req_skills)} required skills matched."
            hard_gaps.append(cap_applied)
        elif required_overlap_ratio < 0.75:
            if capped_total > 79:
                capped_total = 79
            cap_applied = f"Moderate Match — {len(matched_with_proof) + len(skills_without_bullet_proof)}/{len(req_skills)} required skills matched."
            hard_gaps.append(cap_applied)

    is_role_mismatch = (
        jd_family != "other"
        and cand_family != "other"
        and (
            (jd_family == "sales_ops" and cand_family in _TECH_FAMILIES)
            or (cand_family == "sales_ops" and jd_family in _TECH_FAMILIES)
        )
    )
    if is_role_mismatch:
        if capped_total > 55:
            capped_total = 55
        msg = "Role mismatch: JD is outside your primary engineering track."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    if len(missing_required) >= 2:
        if capped_total > 74:
            capped_total = 74
        gap_list = ", ".join(missing_required[:5])
        msg = f"{len(missing_required)} missing must-have skills ({gap_list})."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    if min_years is not None and min_years >= 2.0 and eff_years < 0.5 * min_years:
        if capped_total > 68:
            capped_total = 68
        msg = f"Experience deficit: JD asks for {min_years:g}+ yrs, profile shows {eff_years:g} yrs."
        hard_gaps.append(msg)
        if not cap_applied:
            cap_applied = msg

    # Only allow 80–95+ when required_overlap_ratio >= 0.75 AND not a role mismatch
    if capped_total >= 80 and (required_overlap_ratio < 0.75 or is_role_mismatch):
        capped_total = 79

    if required_overlap_ratio == 0.0 and req_skills:
        fit_label = "Low Match — Missing core required skills"
    elif required_overlap_ratio < 0.30 and req_skills:
        fit_label = "Weak Match"
    elif required_overlap_ratio < 0.50 and req_skills:
        fit_label = "Partial Match"
    elif capped_total >= 80:
        fit_label = "Strong Match"
    elif capped_total >= 60:
        fit_label = "Moderate Match"
    else:
        fit_label = "Stretch / Risky"

    why_you_pass: list[str] = []
    if matched_with_proof:
        why_you_pass.append(
            f"Verified proof in experience/projects for {len(matched_with_proof)}/{max(1, len(req_skills))} required skills ({', '.join(matched_with_proof[:5])})."
        )
    else:
        why_you_pass.append("Resume is structured cleanly into ATS-parseable sections.")
    if metric_hits > 0:
        why_you_pass.append(
            f"Strong measurable outcomes ({metric_hits} quantified metrics across your bullets)."
        )
    else:
        why_you_pass.append(f"Experience level ({eff_years:g} yrs) evaluated against role requirements.")

    watch_out_for: list[str] = []
    if is_role_mismatch:
        watch_out_for.append("Role mismatch: JD is outside your primary engineering track.")
    if missing_required:
        watch_out_for.append(
            f"Missing must-have skills (not added to resume): {', '.join(missing_required[:5])}."
        )
    elif skills_without_bullet_proof:
        watch_out_for.append(
            f"Mention {', '.join(skills_without_bullet_proof[:3])} inside a Work Experience bullet for full 1.0x credit."
        )
    if min_years is not None and eff_years < min_years and len(watch_out_for) < 2:
        watch_out_for.append(f"JD requests {min_years:g}+ years; profile shows {eff_years:g} years.")
    if not watch_out_for:
        watch_out_for.append("No major hard gaps detected — keep your top relevant bullets first.")

    return {
        "overall_score": int(capped_total),
        "score": int(capped_total),  # backwards-compatible alias
        "required_overlap_ratio": round(required_overlap_ratio, 3),
        "fit_label": fit_label,
        "cap_applied": cap_applied,
        "breakdown": {
            "required_skills": int(req_score),
            "semantic_fit": int(semantic_fit),
            "experience": int(experience_score),
            "impact": int(impact_score),
            "formatting": int(formatting_score),
        },
        "jd_requirements": jd_req,
        "matched_keywords": matched_with_proof + skills_without_bullet_proof,
        "matched_with_proof": matched_with_proof,
        "skills_without_bullet_proof": skills_without_bullet_proof,
        "missing_keywords": missing_required,
        "missing_required": missing_required,
        "missing_preferred": missing_preferred,
        "missing_keyword_count": len(missing_required),
        "hard_gaps": hard_gaps,
        "why_you_pass": why_you_pass[:2],
        "watch_out_for": watch_out_for[:2],
    }
