from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.companies_registry import (
    COMPANIES_BY_NAME,
    COMPANIES_REGISTRY,
    load_companies_registry,
)
from app.db.models import Company, Job
from app.fetchers.diagnostics import resolve_canonical_ats
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.walkin_parser import classify_walkin_category, extract_walkin_details
from app.fetchers.utils import (
    classify_normalized_role,
    extract_city_names,
    extract_skills,
    normalize_india_locations,
    normalize_workplace_type,
)
from app.core.timezone import IST_ZONE
from app.schemas.job import (
    CompanyTelemetry,
    NormalizedJob,
    RawJobPosting,
    SyncSummary,
)
from app.services.ats_scorer import parse_jd_requirements_deterministic
from app.services.sla_service import refund_open_requests_for_closed_jobs

# Stale threshold at ingestion time (nightly maintenance also archives >45d posted / >7d unseen)
FRESHNESS_ACTIVE_WINDOW_DAYS = 60


def compute_job_content_hash(
    *,
    external_job_id: str,
    title: str,
    description: str | None = None,
    locations: list[str] | None = None,
    apply_url: str = "",
    raw_experience_text: str | None = None,
) -> str:
    """Deterministic SHA-256 fingerprint for deduplicating unchanged job descriptions."""
    payload = json.dumps(
        {
            "id": external_job_id.strip(),
            "title": title.strip(),
            "desc": (description or "").strip(),
            "locs": sorted(str(l).strip() for l in (locations or [])),
            "url": apply_url.strip(),
            "exp": (raw_experience_text or "").strip(),
        },
        sort_keys=True,
        ensure_ascii=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def parse_posted_at(raw_date: str | datetime | None) -> datetime | None:
    """Parse ISO or common date strings into timezone-aware UTC datetimes; None on unparseable."""
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date if raw_date.tzinfo else raw_date.replace(tzinfo=timezone.utc)
    text = str(raw_date).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def is_stale_posting(posted_at: datetime | None, now: datetime | None = None) -> bool:
    """Return True if a job's posted_at timestamp is strictly older than 60 days."""
    if posted_at is None:
        return False
    ref = now or datetime.now(timezone.utc)
    return posted_at < (ref - timedelta(days=FRESHNESS_ACTIVE_WINDOW_DAYS))


def coerce_raw_job(item: RawJobPosting | NormalizedJob | dict[str, Any]) -> RawJobPosting:
    """Coerce fetcher or submission payloads into RawJobPosting, stripping derived fields."""
    if isinstance(item, RawJobPosting):
        return item

    if isinstance(item, NormalizedJob):
        meta: dict[str, Any] = {}
        if item.experience_range:
            meta["experience_range"] = item.experience_range
        return RawJobPosting(
            external_job_id=item.external_job_id,
            company_name=item.company_name,
            title=item.title,
            description=item.description,
            locations=list(item.locations or []),
            workplace_type=item.workplace_type,
            raw_experience_text=item.experience_range,
            raw_metadata=meta,
            skills_hint=list(item.skills or []),
            apply_url=item.apply_url,
            posted_at=item.posted_at,
            content_hash=item.content_hash,
            is_walkin=item.is_walkin,
            walkin_date=item.walkin_date,
            walkin_time_slot=item.walkin_time_slot,
            walkin_venue=item.walkin_venue,
            walkin_city=item.walkin_city,
            walkin_documents_required=item.walkin_documents_required,
            walkin_poc_details=item.walkin_poc_details,
            walkin_category=item.walkin_category,
            source_post_url=item.source_post_url,
            review_status=item.review_status,
        )

    if isinstance(item, dict):
        allowed_keys = set(RawJobPosting.model_fields.keys())
        meta = dict(item.get("raw_metadata") or {})
        raw_exp = item.get("raw_experience_text") or item.get("experience_range")
        if raw_exp and "experience_range" not in meta:
            meta["experience_range"] = raw_exp
        cleaned = {k: v for k, v in item.items() if k in allowed_keys}
        cleaned.setdefault("raw_metadata", meta)
        if raw_exp and "raw_experience_text" not in cleaned:
            cleaned["raw_experience_text"] = str(raw_exp)
        if "skills" in item and "skills_hint" not in cleaned:
            cleaned["skills_hint"] = list(item.get("skills") or [])
        return RawJobPosting.model_validate(cleaned)

    raise TypeError(f"Unsupported job payload type: {type(item).__name__}")


def normalize_raw_job(
    item: RawJobPosting | NormalizedJob | dict[str, Any],
) -> NormalizedJob:
    """Single mandatory normalization gate applied to every job before DB upsert."""
    raw = coerce_raw_job(item)

    exp_meta: dict[str, Any] = dict(raw.raw_metadata or {})
    if raw.raw_experience_text and "raw_experience_text" not in exp_meta:
        exp_meta["raw_experience_text"] = raw.raw_experience_text

    parsed_exp = extract_experience_range(
        title=raw.title,
        description=raw.description,
        raw_metadata=exp_meta or raw.raw_experience_text,
    )

    extracted = extract_skills(raw.title, raw.description, raw.raw_experience_text)
    merged_skills = list(
        dict.fromkeys([s.strip() for s in [*extracted, *(raw.skills_hint or [])] if s and s.strip()])
    )[:10]

    normalized_role = classify_normalized_role(raw.title, merged_skills)
    norm_locations = normalize_india_locations(raw.locations or [], filter_to_india=False) or (
        raw.locations or ["India"]
    )
    workplace = normalize_workplace_type(raw.workplace_type, raw.title, raw.description, *norm_locations)
    city_names = extract_city_names(norm_locations, workplace)
    walkin_info = extract_walkin_details(
        title=raw.title,
        description=raw.description,
        locations=city_names or norm_locations,
        explicit_is_walkin=raw.is_walkin,
        explicit_date=raw.walkin_date,
        explicit_time_slot=raw.walkin_time_slot,
        explicit_venue=raw.walkin_venue,
        explicit_city=raw.walkin_city,
        explicit_documents=raw.walkin_documents_required,
        explicit_poc=raw.walkin_poc_details,
        raw_metadata=raw.raw_metadata if isinstance(raw.raw_metadata, dict) else None,
    )

    c_hash = raw.content_hash or (
        raw.raw_metadata.get("content_hash") if isinstance(raw.raw_metadata, dict) else None
    )
    if not c_hash:
        c_hash = compute_job_content_hash(
            external_job_id=raw.external_job_id,
            title=raw.title,
            description=raw.description,
            locations=norm_locations,
            apply_url=raw.apply_url,
            raw_experience_text=raw.raw_experience_text,
        )

    return NormalizedJob(
        external_job_id=raw.external_job_id.strip(),
        company_name=raw.company_name.strip(),
        title=raw.title.strip(),
        description=raw.description.strip()[:12000] if raw.description else None,
        normalized_role=normalized_role,
        seniority_level=parsed_exp.seniority_level,
        locations=norm_locations,
        city_names=city_names,
        workplace_type=workplace,
        experience_range=parsed_exp.experience_label,
        experience_min_years=parsed_exp.min_experience_years,
        experience_max_years=parsed_exp.max_experience_years,
        experience_label=parsed_exp.experience_label,
        skills=merged_skills,
        apply_url=raw.apply_url.strip(),
        posted_at=raw.posted_at,
        content_hash=str(c_hash)[:64],
        is_walkin=walkin_info.is_walkin,
        walkin_date=walkin_info.walkin_date,
        walkin_time_slot=walkin_info.walkin_time_slot,
        walkin_venue=walkin_info.walkin_venue,
        walkin_city=walkin_info.walkin_city,
        walkin_documents_required=walkin_info.walkin_documents_required,
        walkin_poc_details=walkin_info.walkin_poc_details,
        walkin_category=(
            classify_walkin_category(raw.title, raw.description, raw.walkin_category)
            if walkin_info.is_walkin
            else None
        ),
        source_post_url=(raw.source_post_url or "").strip()[:500] or None,
        review_status=(raw.review_status or "approved")[:20],
    )


def _normalize_company_slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return cleaned[:120] or "company"


async def sync_registry_to_db(session: AsyncSession) -> int:
    """Dynamically load companies_registry.json and sync names/metadata into PostgreSQL."""
    registry_entries = load_companies_registry(scope="all_india", include_inactive=True)
    seen_names: set[str] = set()
    seen_slugs: set[str] = set()
    entries: list[dict[str, Any]] = []
    for cfg in registry_entries:
        name_key = cfg.name.strip().lower()
        slug_key = cfg.slug.strip().lower()
        if not name_key or not slug_key or name_key in seen_names or slug_key in seen_slugs:
            continue
        seen_names.add(name_key)
        seen_slugs.add(slug_key)
        canon_ats_type, canon_ats_slug = resolve_canonical_ats(cfg)
        entries.append(
            {
                "name": cfg.name.strip(),
                "slug": cfg.slug.strip(),
                "logo_url": cfg.logo_url,
                "career_portal_url": cfg.career_portal_url,
                "ats_type": canon_ats_type,
                "ats_slug": canon_ats_slug,
                "is_active": cfg.active,
            }
        )
    if not entries:
        return 0

    existing_rows = (await session.execute(select(Company))).scalars().all()
    by_slug: dict[str, Company] = {c.slug.lower(): c for c in existing_rows}
    by_name: dict[str, Company] = {c.name.lower(): c for c in existing_rows}

    to_insert: list[dict[str, Any]] = []
    for item in entries:
        slug_k = item["slug"].lower()
        name_k = item["name"].lower()
        match = by_slug.get(slug_k) or by_name.get(name_k)
        if match is not None:
            # Update name cleanly when slug matches and the target name isn't owned by another row
            owner_of_name = by_name.get(name_k)
            if (owner_of_name is None or owner_of_name.id == match.id) and match.name != item["name"]:
                by_name.pop(match.name.lower(), None)
                match.name = item["name"]
                by_name[name_k] = match
            if item["logo_url"] is not None:
                match.logo_url = item["logo_url"]
            if item["career_portal_url"]:
                match.career_portal_url = item["career_portal_url"]
            if item.get("ats_type") and (
                not match.ats_type
                or (match.ats_type == "ai_scout" and item["ats_type"] != "ai_scout")
                or (item["ats_type"] in {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "zwayam", "zohorecruit", "recruitee", "rippling", "bamboohr", "successfactors", "manatal", "gem", "recruiterbox", "pinpoint", "teamtailor", "personio", "atlassian", "amazon", "workday"} and match.ats_type != item["ats_type"])
            ):
                match.ats_type = str(item["ats_type"])[:30]
            if item.get("ats_slug") and (
                not match.ats_slug
                or match.ats_slug != item["ats_slug"]
            ):
                match.ats_slug = str(item["ats_slug"])[:255]
            match.is_active = bool(item["is_active"])
        else:
            to_insert.append(
                {
                    "name": item["name"],
                    "slug": item["slug"],
                    "logo_url": item["logo_url"],
                    "career_portal_url": item["career_portal_url"],
                    "ats_type": str(item["ats_type"])[:30] if item.get("ats_type") else None,
                    "ats_slug": str(item["ats_slug"])[:255] if item.get("ats_slug") else None,
                    "active_jobs_count": 0,
                    "is_active": item["is_active"],
                }
            )

    chunk_size = 1000
    for idx in range(0, len(to_insert), chunk_size):
        chunk = to_insert[idx : idx + chunk_size]
        insert_stmt = pg_insert(Company).values(chunk)
        await session.execute(
            insert_stmt.on_conflict_do_nothing(index_elements=[Company.slug])
        )
    await session.commit()
    return len(entries)


seed_all_companies = sync_registry_to_db


async def ensure_company(
    session: AsyncSession,
    company_name: str,
    *,
    slug_to_id_cache: dict[str, UUID] | None = None,
) -> Company:
    """Get or auto-discover a company record (`is_active=True`), updating slug cache."""
    clean_name = company_name.strip()[:120]
    cfg = COMPANIES_BY_NAME.get(clean_name)
    slug = cfg.slug if cfg else _normalize_company_slug(clean_name)
    portal_url = cfg.career_portal_url if cfg else ""
    logo_url = cfg.logo_url if cfg else None
    is_active = cfg.active if cfg else True

    if slug_to_id_cache is not None and slug in slug_to_id_cache:
        existing = await session.get(Company, slug_to_id_cache[slug])
        if existing is not None:
            return existing

    # Check if slug exists under slightly different casing/name to avoid unique-slug collisions
    by_slug = (
        await session.execute(select(Company).where(Company.slug == slug))
    ).scalar_one_or_none()
    if by_slug is not None:
        if slug_to_id_cache is not None:
            slug_to_id_cache[slug] = by_slug.id
        return by_slug

    stmt = (
        pg_insert(Company)
        .values(
            name=clean_name,
            slug=slug,
            logo_url=logo_url,
            career_portal_url=portal_url,
            active_jobs_count=0,
            is_active=is_active,
        )
        .on_conflict_do_update(
            index_elements=[Company.name],
            set_={
                "slug": slug,
                "logo_url": func.coalesce(Company.logo_url, logo_url),
                "career_portal_url": func.coalesce(Company.career_portal_url, portal_url),
                "is_active": is_active,
            },
        )
        .returning(Company)
    )
    result = await session.execute(stmt)
    comp = result.scalar_one()
    if slug_to_id_cache is not None:
        slug_to_id_cache[comp.slug] = comp.id
    return comp


async def normalize_and_upsert_job(
    session: AsyncSession,
    raw_job: RawJobPosting | NormalizedJob | dict[str, Any],
    *,
    company: Company | None = None,
    source_type: str = "synced_portal",
    submitted_by_user_id: UUID | None = None,
    is_active_override: bool | None = None,
    review_status_override: str | None = None,
    commit: bool = True,
) -> tuple[Job, bool]:
    """Central single-job normalization and idempotent PostgreSQL upsert gate."""
    normalized = normalize_raw_job(raw_job)
    target_company = company or await ensure_company(session, normalized.company_name)

    now = datetime.now(timezone.utc)
    today_date = now.astimezone(IST_ZONE).date()
    posted_dt = parse_posted_at(normalized.posted_at)
    active_flag = not is_stale_posting(posted_dt, now)
    if normalized.is_walkin and normalized.walkin_date is not None and normalized.walkin_date < today_date:
        active_flag = False
    if is_active_override is not None:
        active_flag = is_active_override
    effective_review_status = (review_status_override or normalized.review_status or "approved")[:20]

    existing = (
        await session.execute(
            select(Job).where(
                Job.company_id == target_company.id,
                func.lower(Job.external_job_id) == normalized.external_job_id.lower(),
            )
        )
    ).scalar_one_or_none()

    created = existing is None
    if existing is not None:
        existing.title = normalized.title
        if normalized.description:
            existing.description = normalized.description
        existing.normalized_role = normalized.normalized_role
        existing.seniority_level = normalized.seniority_level
        existing.locations = normalized.city_names or normalized.locations or ["India"]
        existing.workplace_type = normalized.workplace_type
        existing.experience_min_years = normalized.experience_min_years
        existing.experience_max_years = normalized.experience_max_years
        existing.experience_label = normalized.experience_label
        existing.skills = normalized.skills
        existing.jd_requirements = parse_jd_requirements_deterministic(normalized)
        existing.apply_url = normalized.apply_url
        existing.content_hash = normalized.content_hash
        if posted_dt is not None:
            existing.posted_at = posted_dt
        existing.last_seen_at = now
        existing.is_active = active_flag
        existing.is_walkin = normalized.is_walkin
        existing.walkin_date = normalized.walkin_date
        existing.walkin_time_slot = normalized.walkin_time_slot
        existing.walkin_venue = normalized.walkin_venue
        existing.walkin_city = normalized.walkin_city
        existing.walkin_documents_required = normalized.walkin_documents_required
        existing.walkin_poc_details = normalized.walkin_poc_details
        existing.walkin_category = normalized.walkin_category
        if normalized.source_post_url:
            existing.source_post_url = normalized.source_post_url
        existing.review_status = effective_review_status
        job_row = existing
    else:
        job_row = Job(
            company_id=target_company.id,
            external_job_id=normalized.external_job_id,
            title=normalized.title,
            description=normalized.description,
            normalized_role=normalized.normalized_role,
            seniority_level=normalized.seniority_level,
            locations=normalized.city_names or normalized.locations or ["India"],
            workplace_type=normalized.workplace_type,
            experience_min_years=normalized.experience_min_years,
            experience_max_years=normalized.experience_max_years,
            experience_label=normalized.experience_label,
            skills=normalized.skills,
            jd_requirements=parse_jd_requirements_deterministic(normalized),
            apply_url=normalized.apply_url,
            content_hash=normalized.content_hash,
            posted_at=posted_dt,
            first_seen_at=now,
            last_seen_at=now,
            is_active=active_flag,
            source_type=source_type,
            submitted_by_user_id=submitted_by_user_id,
            is_walkin=normalized.is_walkin,
            walkin_date=normalized.walkin_date,
            walkin_time_slot=normalized.walkin_time_slot,
            walkin_venue=normalized.walkin_venue,
            walkin_city=normalized.walkin_city,
            walkin_documents_required=normalized.walkin_documents_required,
            walkin_poc_details=normalized.walkin_poc_details,
            walkin_category=normalized.walkin_category,
            source_post_url=normalized.source_post_url,
            review_status=effective_review_status,
        )
        session.add(job_row)

    await session.flush()
    if not active_flag:
        await refund_open_requests_for_closed_jobs(session, [job_row.id], commit=False)

    active_count = int(
        (
            await session.execute(
                select(func.count(Job.id)).where(
                    Job.company_id == target_company.id,
                    Job.is_active.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )
    target_company.active_jobs_count = active_count

    if commit:
        await session.commit()
        await session.refresh(job_row)

    return job_row, created


async def normalize_and_upsert_batch(
    session: AsyncSession,
    jobs: list[RawJobPosting | NormalizedJob],
    telemetry: list[CompanyTelemetry],
    *,
    mark_missing_inactive: bool = False,
) -> SyncSummary:
    """Central 1,000-row batch ingestion gate with auto-company discovery & India filter."""
    await seed_all_companies(session)
    now = datetime.now(timezone.utc)
    today_ist = now.astimezone(IST_ZONE).date()
    stale_cutoff = now - timedelta(days=FRESHNESS_ACTIVE_WINDOW_DAYS)

    # Preload slug -> company_id cache into memory for fast 10,000+ company scaling
    existing_comp_rows = (
        await session.execute(select(Company.slug, Company.id))
    ).all()
    slug_to_id_cache: dict[str, UUID] = {slug: cid for slug, cid in existing_comp_rows}

    jobs_by_company: dict[str, list[NormalizedJob]] = {}
    for raw_item in jobs:
        normalized = normalize_raw_job(raw_item)
        all_locs = [*(normalized.locations or []), *(normalized.city_names or [])]
        if all_locs and not (
            any(is_india_or_india_remote(loc) for loc in all_locs)
            or any(loc.strip().lower() == "india" for loc in all_locs)
        ):
            continue
        jobs_by_company.setdefault(normalized.company_name, []).append(normalized)

    telemetry_map = {t.company: t for t in telemetry}
    inserted_count = 0
    updated_count = 0
    skipped_unchanged_total = 0
    marked_inactive_count = 0

    all_company_names = list(
        dict.fromkeys([t.company for t in telemetry] + list(jobs_by_company.keys()))
    )

    for company_name in all_company_names:
        company = await ensure_company(
            session,
            company_name,
            slug_to_id_cache=slug_to_id_cache,
        )
        company_jobs = jobs_by_company.get(company_name, [])
        t_info = telemetry_map.get(company_name)

        comp_inserted = 0
        comp_updated = 0
        comp_skipped = 0
        comp_archived = 0

        if company_jobs:
            ext_ids = [j.external_job_id for j in company_jobs]
            existing_res = await session.execute(
                select(Job.external_job_id, Job.content_hash, Job.is_active).where(
                    Job.company_id == company.id,
                    Job.external_job_id.in_(ext_ids),
                )
            )
            existing_map: dict[str, tuple[str | None, bool]] = {
                ext_id: (c_hash, bool(is_act))
                for ext_id, c_hash, is_act in existing_res.all()
            }

            rows: list[dict[str, Any]] = []
            unchanged_ids: list[str] = []
            active_ext_ids: list[str] = []

            for job in company_jobs:
                posted_dt = parse_posted_at(job.posted_at)
                is_fresh = not is_stale_posting(posted_dt, now)
                if job.is_walkin and job.walkin_date is not None and job.walkin_date < today_ist:
                    is_fresh = False

                existing_entry = existing_map.get(job.external_job_id)
                if existing_entry is None:
                    if not is_fresh:
                        continue
                    comp_inserted += 1
                    active_ext_ids.append(job.external_job_id)
                else:
                    prev_hash, prev_active = existing_entry
                    if is_fresh:
                        active_ext_ids.append(job.external_job_id)
                    if is_fresh and prev_active and prev_hash and prev_hash == job.content_hash:
                        comp_skipped += 1
                        unchanged_ids.append(job.external_job_id)
                        continue
                    comp_updated += 1

                jd_req_parsed = parse_jd_requirements_deterministic(job)
                rows.append(
                    {
                        "company_id": company.id,
                        "external_job_id": job.external_job_id,
                        "title": job.title,
                        "description": job.description,
                        "normalized_role": job.normalized_role,
                        "seniority_level": job.seniority_level,
                        "locations": job.city_names or job.locations or ["India"],
                        "workplace_type": job.workplace_type,
                        "experience_min_years": job.experience_min_years,
                        "experience_max_years": job.experience_max_years,
                        "experience_label": job.experience_label or job.experience_range,
                        "skills": job.skills,
                        "jd_requirements": jd_req_parsed,
                        "apply_url": job.apply_url,
                        "content_hash": job.content_hash,
                        "posted_at": posted_dt,
                        "first_seen_at": now,
                        "last_seen_at": now,
                        "is_active": is_fresh,
                        "source_type": "synced_portal",
                        "is_walkin": job.is_walkin,
                        "walkin_date": job.walkin_date,
                        "walkin_time_slot": job.walkin_time_slot,
                        "walkin_venue": job.walkin_venue,
                        "walkin_city": job.walkin_city,
                        "walkin_documents_required": job.walkin_documents_required,
                        "walkin_poc_details": job.walkin_poc_details,
                        "walkin_category": job.walkin_category,
                        "source_post_url": job.source_post_url,
                    }
                )

            if unchanged_ids:
                for idx in range(0, len(unchanged_ids), 500):
                    await session.execute(
                        update(Job)
                        .where(
                            Job.company_id == company.id,
                            Job.external_job_id.in_(unchanged_ids[idx : idx + 500]),
                        )
                        .values(last_seen_at=now)
                    )

            chunk_size = 1000
            for idx in range(0, len(rows), chunk_size):
                chunk = rows[idx : idx + chunk_size]
                insert_stmt = pg_insert(Job).values(chunk)
                upsert_stmt = insert_stmt.on_conflict_do_update(
                    constraint="uq_jobs_company_external_id",
                    set_={
                        "title": insert_stmt.excluded.title,
                        "description": func.coalesce(
                            insert_stmt.excluded.description, Job.description
                        ),
                        "normalized_role": insert_stmt.excluded.normalized_role,
                        "seniority_level": insert_stmt.excluded.seniority_level,
                        "locations": insert_stmt.excluded.locations,
                        "workplace_type": insert_stmt.excluded.workplace_type,
                        "experience_min_years": insert_stmt.excluded.experience_min_years,
                        "experience_max_years": insert_stmt.excluded.experience_max_years,
                        "experience_label": insert_stmt.excluded.experience_label,
                        "skills": insert_stmt.excluded.skills,
                        "jd_requirements": insert_stmt.excluded.jd_requirements,
                        "apply_url": insert_stmt.excluded.apply_url,
                        "content_hash": insert_stmt.excluded.content_hash,
                        "posted_at": insert_stmt.excluded.posted_at,
                        "last_seen_at": now,
                        "is_active": insert_stmt.excluded.is_active,
                        "source_type": "synced_portal",
                        "is_walkin": insert_stmt.excluded.is_walkin,
                        "walkin_date": insert_stmt.excluded.walkin_date,
                        "walkin_time_slot": insert_stmt.excluded.walkin_time_slot,
                        "walkin_venue": insert_stmt.excluded.walkin_venue,
                        "walkin_city": insert_stmt.excluded.walkin_city,
                        "walkin_documents_required": insert_stmt.excluded.walkin_documents_required,
                        "walkin_poc_details": insert_stmt.excluded.walkin_poc_details,
                        "walkin_category": insert_stmt.excluded.walkin_category,
                        "source_post_url": func.coalesce(
                            insert_stmt.excluded.source_post_url, Job.source_post_url
                        ),
                    },
                )
                await session.execute(upsert_stmt)

            if (
                mark_missing_inactive
                and t_info is not None
                and t_info.status == "success"
                and active_ext_ids
            ):
                deactivate_stmt = (
                    update(Job)
                    .where(
                        Job.company_id == company.id,
                        Job.is_active.is_(True),
                        Job.source_type == "synced_portal",
                        Job.external_job_id.notin_(active_ext_ids),
                    )
                    .values(is_active=False)
                )
                deact_res = await session.execute(deactivate_stmt)
                comp_archived += int(deact_res.rowcount or 0)

        # Always deactivate stale jobs (>60 days old) for this company
        stale_res = await session.execute(
            update(Job)
            .where(
                Job.company_id == company.id,
                Job.is_active.is_(True),
                Job.posted_at.is_not(None),
                Job.posted_at < stale_cutoff,
            )
            .values(is_active=False)
        )
        comp_archived += int(stale_res.rowcount or 0)

        active_count_res = await session.execute(
            select(func.count(Job.id)).where(
                Job.company_id == company.id,
                Job.is_active.is_(True),
            )
        )
        company.active_jobs_count = int(active_count_res.scalar_one() or 0)
        if t_info is not None:
            t_info.new_inserted = comp_inserted
            t_info.updated = comp_updated
            t_info.skipped_unchanged = comp_skipped
            t_info.archived = comp_archived
            company.last_synced_at = now
            company.last_sync_status = t_info.status
            if t_info.error_message:
                company.last_sync_message = t_info.error_message
            else:
                company.last_sync_message = (
                    f"Fetched {t_info.fetched} jobs; "
                    f"{t_info.india_matched} matched India; "
                    f"{t_info.jobs_fetched} kept after date filter"
                )

        inserted_count += comp_inserted
        updated_count += comp_updated
        skipped_unchanged_total += comp_skipped
        marked_inactive_count += comp_archived

    if marked_inactive_count > 0:
        await refund_open_requests_for_closed_jobs(session, commit=False)

    total_active_res = await session.execute(
        select(func.count(Job.id)).where(Job.is_active.is_(True))
    )
    total_active = int(total_active_res.scalar_one() or 0)
    await session.commit()

    return SyncSummary(
        inserted=inserted_count,
        updated=updated_count,
        skipped_unchanged=skipped_unchanged_total,
        marked_inactive=marked_inactive_count,
        purged_archived=0,
        total_active=total_active,
        persisted_to_db=True,
        db_error=None,
    )
