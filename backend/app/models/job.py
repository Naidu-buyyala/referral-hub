from __future__ import annotations

from typing import Any

from sqlalchemy import event

from app.db.models import Company, Job
from app.fetchers.experience_parser import extract_experience_range


def enforce_job_normalization_guardrail(
    _mapper: Any,
    _connection: Any,
    target: Job,
) -> None:
    """SQLAlchemy before_insert / before_update guardrail on Job.

    Guarantees that even direct ORM inserts or admin scripts never leave
    `experience_min_years` unset or contradicting the seniority title floor
    whenever `title` or `description` is present.
    """
    if not (target.title or target.description):
        return

    parsed = extract_experience_range(
        target.title,
        target.description,
        {"experience_range": target.experience_label} if target.experience_label else None,
    )

    contradicts_floor = (
        parsed.seniority_floor is not None
        and target.experience_min_years is not None
        and target.experience_min_years < parsed.seniority_floor
    )

    if target.experience_min_years is None or contradicts_floor:
        target.experience_min_years = parsed.min_experience_years
        target.experience_max_years = parsed.max_experience_years
        if parsed.experience_label is not None:
            target.experience_label = parsed.experience_label
    elif target.experience_label is None and parsed.experience_label is not None:
        target.experience_label = parsed.experience_label

    if not target.seniority_level or contradicts_floor:
        target.seniority_level = parsed.seniority_level


event.listen(Job, "before_insert", enforce_job_normalization_guardrail)
event.listen(Job, "before_update", enforce_job_normalization_guardrail)

__all__ = ["Company", "Job", "enforce_job_normalization_guardrail"]
