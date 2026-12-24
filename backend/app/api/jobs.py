import hashlib
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote_plus
from uuid import UUID, uuid4

from bs4 import BeautifulSoup
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import Text, and_, case, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.companies_registry import COMPANIES_BY_SLUG
from app.core.config import get_settings
from app.core.security import get_current_user, get_optional_current_user
from app.core.timezone import IST_ZONE
from app.db.models import (
    Company,
    CompanyInsight,
    CompanyWaitlist,
    Job,
    ReferrerInvite,
    ReferrerVerification,
    User,
    WalkinAttendee,
)
from app.db.repository import ensure_company, seed_all_companies
from app.db.session import get_db
from app.fetchers.utils import classify_normalized_role
from app.fetchers.walkin_parser import DEFAULT_WALKIN_DOCUMENTS, classify_walkin_category
from app.fetchers.walkin_scout import is_valid_walkin_drive, parse_walkin_post_with_ai
from app.schemas.job import (
    CheckoutJobLookupOut,
    CompanyFacetItem,
    CompanyPublicOut,
    HydrateDescriptionResponse,
    InspectUrlRequest,
    InspectUrlResponse,
    JobCardOut,
    JobDetailOut,
    JobsFacetsResponse,
    LocationFacetItem,
    PaginatedJobsResponse,
    RawJobPosting,
    RoleFacetItem,
    SkillFacetItem,
    SortByOption,
    WorkplaceFacetItem,
)
from app.services.custom_job_service import inspect_career_url
from app.services.job_description_hydrator import (
    HYDRATION_TIMEOUT_SECONDS,
    clear_hydration_cooldown,
    hydrate_job_description,
    is_placeholder_description,
    is_truncated_teaser_description,
    mark_hydration_attempted,
    should_attempt_hydration,
)
from app.services.job_ingestion_service import normalize_and_upsert_job
from app.services.match_scorer import compute_match_score
from app.services.profile_service import calculate_completion_percentage

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])
companies_router = APIRouter(prefix="/api/v1/companies", tags=["companies"])
public_router = APIRouter(prefix="/api/v1/public", tags=["public"])
walkins_router = APIRouter(prefix="/api/v1/walkins", tags=["walkins"])

_STATS_CACHE: dict[str, object] = {"expires_at": 0.0, "payload": None}


def _row_to_job_card(
    job: Job,
    company: Company,
    verified_referrers_count: int = 0,
    match_score: int | None = None,
    attendee_count: int = 0,
    user_attending: bool = False,
    insights_count: int = 0,
) -> JobCardOut:
    return JobCardOut(
        id=job.id,
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        verified_referrers_count=verified_referrers_count,
        insights_count=insights_count,
        external_job_id=job.external_job_id,
        title=job.title,
        normalized_role=job.normalized_role,
        seniority_level=job.seniority_level,
        locations=job.locations or [],
        workplace_type=job.workplace_type,
        experience_min_years=job.experience_min_years,
        experience_max_years=job.experience_max_years,
        experience_label=job.experience_label,
        skills=job.skills or [],
        apply_url=job.apply_url,
        posted_at=job.posted_at,
        first_seen_at=job.first_seen_at,
        last_seen_at=job.last_seen_at,
        is_active=job.is_active,
        match_score=match_score,
        is_walkin=bool(job.is_walkin),
        walkin_date=job.walkin_date,
        walkin_time_slot=job.walkin_time_slot,
        walkin_venue=job.walkin_venue,
        walkin_city=job.walkin_city,
        walkin_documents_required=job.walkin_documents_required,
        walkin_poc_details=job.walkin_poc_details,
        walkin_category=job.walkin_category,
        source_post_url=job.source_post_url,
        review_status=job.review_status,
        attendee_count=attendee_count,
        user_attending=user_attending,
    )


@companies_router.get("", response_model=list[CompanyPublicOut])
async def list_companies(
    search: str | None = Query(default=None, description="Search companies by name or slug"),
    limit: int = Query(default=50, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    has_active_jobs: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> list[CompanyPublicOut]:
    """Return active companies dynamically with server-side search and pagination."""
    total_cnt = int((await db.execute(select(func.count(Company.id)))).scalar_one() or 0)
    if total_cnt == 0:
        await seed_all_companies(db)

    ref_subq = (
        select(
            ReferrerVerification.company_id.label("cid"),
            func.count(ReferrerVerification.id).label("ref_cnt"),
        )
        .where(ReferrerVerification.verification_status == "approved")
        .group_by(ReferrerVerification.company_id)
        .subquery()
    )

    filters = [Company.is_active.is_(True)]
    if search and search.strip():
        pat = f"%{search.strip()}%"
        filters.append(or_(Company.name.ilike(pat), Company.slug.ilike(pat)))
    if has_active_jobs:
        filters.append(Company.active_jobs_count > 0)

    stmt = (
        select(
            Company,
            func.coalesce(ref_subq.c.ref_cnt, 0).label("ref_cnt"),
        )
        .outerjoin(ref_subq, ref_subq.c.cid == Company.id)
        .where(and_(*filters))
        .order_by(
            func.coalesce(ref_subq.c.ref_cnt, 0).desc(),
            Company.active_jobs_count.desc(),
            Company.name.asc(),
        )
        .offset(offset)
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()

    return [
        CompanyPublicOut(
            id=comp.id,
            name=comp.name,
            slug=comp.slug,
            logo_url=comp.logo_url or (COMPANIES_BY_SLUG[comp.slug].logo_url if comp.slug in COMPANIES_BY_SLUG else None),
            brand_color=COMPANIES_BY_SLUG[comp.slug].brand_color if comp.slug in COMPANIES_BY_SLUG else "#4F46E5",
            career_portal_url=comp.career_portal_url or (COMPANIES_BY_SLUG[comp.slug].career_portal_url if comp.slug in COMPANIES_BY_SLUG else ""),
            allowed_email_domains=list(COMPANIES_BY_SLUG[comp.slug].allowed_email_domains) if comp.slug in COMPANIES_BY_SLUG else [],
            verified_referrers_count=int(ref_cnt or 0),
        )
        for comp, ref_cnt in rows
    ]


class CompanyDemandOut(BaseModel):
    company_id: UUID
    company_name: str
    company_slug: str
    demand_count: int
    verified_referrers_count: int
    already_requested: bool = False
    invite_url: str | None = None
    whatsapp_share_url: str | None = None


def _build_invite_urls(company: Company, user_id: UUID) -> tuple[str, str]:
    invite_path = f"/join-referrer?company={company.slug}&ref={user_id}"
    wa_msg = (
        f"Hey! Candidates on ReferHub are waiting for verified referrals at {company.name}. "
        f"Verify your corporate email in 30s and earn ₹399 per referral: {invite_path}"
    )
    wa_url = f"https://wa.me/?text={quote_plus(wa_msg)}"
    return invite_path, wa_url


@companies_router.post("/{company_id}/request-referrer", response_model=CompanyDemandOut)
async def request_company_referrer(
    company_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CompanyDemandOut:
    """Register candidate demand on a zero-referrer company waitlist and generate a viral invite link."""
    company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    existing_wl = (
        await db.execute(
            select(CompanyWaitlist).where(
                CompanyWaitlist.company_id == company.id,
                CompanyWaitlist.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()

    already_requested = existing_wl is not None
    if existing_wl is None:
        db.add(
            CompanyWaitlist(
                company_id=company.id,
                user_id=current_user.id,
                notify_enabled=True,
            )
        )
    else:
        existing_wl.notify_enabled = True

    existing_invite = (
        await db.execute(
            select(ReferrerInvite).where(
                ReferrerInvite.company_id == company.id,
                ReferrerInvite.inviter_user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing_invite is None:
        db.add(
            ReferrerInvite(
                company_id=company.id,
                inviter_user_id=current_user.id,
                invite_code=uuid4().hex[:16],
            )
        )

    await db.commit()

    demand_count = int(
        (
            await db.execute(
                select(func.count(CompanyWaitlist.id)).where(
                    CompanyWaitlist.company_id == company.id
                )
            )
        ).scalar_one()
        or 0
    )
    ref_count = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.company_id == company.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one()
        or 0
    )
    invite_url, wa_url = _build_invite_urls(company, current_user.id)
    return CompanyDemandOut(
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        demand_count=demand_count,
        verified_referrers_count=ref_count,
        already_requested=already_requested,
        invite_url=invite_url,
        whatsapp_share_url=wa_url,
    )


@companies_router.get("/{company_id}/demand-count", response_model=CompanyDemandOut)
async def get_company_demand_count(
    company_id: UUID,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> CompanyDemandOut:
    """Return live candidate waitlist demand and verified referrer count for a company."""
    company = (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    demand_count = int(
        (
            await db.execute(
                select(func.count(CompanyWaitlist.id)).where(
                    CompanyWaitlist.company_id == company.id
                )
            )
        ).scalar_one()
        or 0
    )
    ref_count = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.company_id == company.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one()
        or 0
    )
    already_req = False
    if current_user is not None:
        already_req = (
            (
                await db.execute(
                    select(CompanyWaitlist.id).where(
                        CompanyWaitlist.company_id == company.id,
                        CompanyWaitlist.user_id == current_user.id,
                    )
                )
            ).scalar_one_or_none()
            is not None
        )

    invite_url, wa_url = (
        _build_invite_urls(company, current_user.id)
        if current_user is not None
        else (f"/join-referrer?company={company.slug}", None)
    )
    return CompanyDemandOut(
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        demand_count=demand_count,
        verified_referrers_count=ref_count,
        already_requested=already_req,
        invite_url=invite_url,
        whatsapp_share_url=wa_url,
    )


@public_router.get("/stats")
async def get_public_stats(db: AsyncSession = Depends(get_db)) -> dict:
    """Cached (60s TTL) platform scale stats returning active companies and India roles."""
    now_mono = time.monotonic()
    cached_payload = _STATS_CACHE.get("payload")
    expires_at = float(_STATS_CACHE.get("expires_at") or 0.0)
    if cached_payload is not None and now_mono < expires_at:
        return dict(cached_payload)  # type: ignore[arg-type]

    total_companies = int(
        (
            await db.execute(
                select(func.count(Company.id)).where(Company.is_active.is_(True))
            )
        ).scalar_one()
        or 0
    )
    total_active_roles = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_active.is_(True),
                    Job.source_type == "synced_portal",
                    Job.is_walkin.is_(False),
                )
            )
        ).scalar_one()
        or 0
    )
    verified_referrers_count = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.verification_status == "approved"
                )
            )
        ).scalar_one()
        or 0
    )

    payload = {
        "total_companies": total_companies,
        "total_active_roles": total_active_roles,
        "verified_referrers_count": verified_referrers_count,
        "cached_at": datetime.now(timezone.utc).isoformat(),
    }
    _STATS_CACHE["payload"] = payload
    _STATS_CACHE["expires_at"] = now_mono + 60.0
    return payload


@router.get("", response_model=PaginatedJobsResponse)
async def list_jobs(
    q: str | None = Query(default=None, description="Keyword search across title, company, and skills"),
    companies: list[str] | None = Query(default=None),
    roles: list[str] | None = Query(default=None),
    locations: list[str] | None = Query(default=None),
    workplace_types: list[str] | None = Query(default=None),
    exp_min: int | None = Query(default=None, ge=0, le=50),
    exp_max: int | None = Query(default=None, ge=0, le=50),
    skills: list[str] | None = Query(default=None),
    posted_within_days: int = Query(default=30, ge=0, le=365),
    shortlist_only: bool = Query(default=False),
    walkin_only: bool = Query(default=False),
    walkin_city: str | None = Query(default=None),
    sort_by: SortByOption = Query(default="newest"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedJobsResponse:
    """Search, filter, and sort active verified India job openings from PostgreSQL."""
    today_date = datetime.now(IST_ZONE).date()
    filters = [
        Job.is_active.is_(True),
        Job.source_type == "synced_portal",
        or_(
            Job.is_walkin.is_(False),
            Job.walkin_date.is_(None),
            Job.walkin_date >= today_date,
        ),
    ]

    if walkin_only:
        filters.append(Job.is_walkin.is_(True))
        if walkin_city and walkin_city.strip() and walkin_city.strip().lower() != "all cities":
            city_clean = walkin_city.strip().lower()
            if city_clean == "ncr":
                ncr_cities = ("gurugram", "gurgaon", "noida", "delhi", "new delhi", "ncr")
                filters.append(
                    or_(
                        func.lower(Job.walkin_city).in_(ncr_cities),
                        Job.locations.overlap(["Gurugram", "Noida", "Delhi", "New Delhi"]),
                    )
                )
            else:
                filters.append(
                    or_(
                        func.lower(Job.walkin_city) == city_clean,
                        Job.locations.overlap([walkin_city.strip()]),
                    )
                )
    else:
        filters.append(Job.is_walkin.is_(False))

    if not walkin_only and posted_within_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=posted_within_days)
        filters.append(
            or_(
                Job.posted_at >= cutoff,
                and_(Job.posted_at.is_(None), Job.last_seen_at >= cutoff),
            )
        )

    shortlist_profile = None
    if shortlist_only:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Sign in to view jobs matched to your profile.",
            )
        shortlist_profile = current_user.candidate_profile

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Job.title.ilike(pattern),
                Company.name.ilike(pattern),
                cast(Job.skills, Text).ilike(pattern),
                cast(Job.locations, Text).ilike(pattern),
            )
        )

    if companies:
        lowered = [c.strip().lower() for c in companies if c.strip()]
        if lowered:
            filters.append(
                or_(
                    func.lower(Company.slug).in_(lowered),
                    func.lower(Company.name).in_(lowered),
                )
            )

    if roles:
        clean_roles = [r.strip() for r in roles if r.strip()]
        if clean_roles:
            filters.append(Job.normalized_role.in_(clean_roles))

    if locations:
        clean_locs = [loc.strip() for loc in locations if loc.strip()]
        if clean_locs:
            filters.append(Job.locations.overlap(clean_locs))

    if workplace_types:
        clean_wp = [w.strip() for w in workplace_types if w.strip()]
        if clean_wp:
            filters.append(Job.workplace_type.in_(clean_wp))

    if exp_min is not None or exp_max is not None:
        filters.append(Job.experience_min_years.is_not(None))
        if exp_min is not None:
            filters.append(
                or_(
                    Job.experience_max_years.is_(None),
                    Job.experience_max_years >= exp_min,
                )
            )
        if exp_max is not None:
            filters.append(Job.experience_min_years <= exp_max)

    if skills:
        clean_skills = [s.strip() for s in skills if s.strip()]
        for skill in clean_skills:
            filters.append(Job.skills.contains(cast([skill], JSONB)))

    where_clause = and_(*filters)

    if sort_by == "company_asc":
        order_clauses = (Company.name.asc(), Job.posted_at.desc().nulls_last(), Job.title.asc())
    elif sort_by == "title_asc":
        order_clauses = (Job.title.asc(), Job.posted_at.desc().nulls_last())
    elif sort_by == "exp_asc":
        order_clauses = (
            Job.experience_min_years.asc().nulls_last(),
            Job.posted_at.desc().nulls_last(),
        )
    elif sort_by == "exp_desc":
        order_clauses = (
            Job.experience_min_years.desc().nulls_last(),
            Job.posted_at.desc().nulls_last(),
        )
    else:  # "newest"
        if walkin_only:
            order_clauses = (
                Job.walkin_date.asc().nulls_last(),
                Job.posted_at.desc().nulls_last(),
                Company.name.asc(),
            )
        else:
            cand_exp_default = (
                float(current_user.candidate_profile.total_experience_years or 0.0)
                if (
                    not shortlist_only
                    and current_user is not None
                    and current_user.candidate_profile is not None
                    and exp_min is None
                    and exp_max is None
                )
                else 0.0
            )
            if cand_exp_default > 0:
                def_lo = max(0, int(math.floor(cand_exp_default - 1.0)))
                def_hi = int(math.ceil(cand_exp_default + 1.0))
                exp_bucket = case(
                    (
                        and_(
                            Job.experience_min_years.is_not(None),
                            Job.experience_min_years <= def_hi,
                            or_(
                                Job.experience_max_years.is_(None),
                                Job.experience_max_years >= def_lo,
                            ),
                        ),
                        0,
                    ),
                    (Job.experience_min_years.is_(None), 1),
                    else_=2,
                )
                order_clauses = (
                    exp_bucket.asc(),
                    Job.posted_at.desc().nulls_last(),
                    Job.last_seen_at.desc(),
                    Company.name.asc(),
                )
            else:
                order_clauses = (
                    Job.posted_at.desc().nulls_last(),
                    Job.last_seen_at.desc(),
                    Company.name.asc(),
                )

    offset = (page - 1) * page_size
    matched_scores: dict[UUID, int] = {}

    if shortlist_only:
        cand_exp = float(shortlist_profile.total_experience_years or 0.0) if shortlist_profile else 0.0
        cand_role = (
            classify_normalized_role(
                (shortlist_profile.headline or ""),
                list(shortlist_profile.skills or []),
            )
            if shortlist_profile
            else "Other"
        )
        exp_lo = max(0, int(math.floor(cand_exp - 1.0))) if cand_exp > 0 else None
        exp_hi = int(math.ceil(cand_exp + 1.0)) if cand_exp > 0 else None

        sql_shortlist_filters = [where_clause]
        if cand_role != "Other" or (exp_lo is not None and exp_hi is not None):
            match_clauses = []
            if cand_role != "Other":
                match_clauses.append(Job.normalized_role == cand_role)
            if exp_lo is not None and exp_hi is not None:
                match_clauses.append(
                    and_(
                        Job.experience_min_years.is_not(None),
                        Job.experience_min_years <= exp_hi,
                        or_(
                            Job.experience_max_years.is_(None),
                            Job.experience_max_years >= exp_lo,
                        ),
                    )
                )
            sql_shortlist_filters.append(or_(*match_clauses))

        candidate_stmt = (
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(*sql_shortlist_filters)
            .order_by(*order_clauses)
            .limit(300)
        )
        all_rows = (await db.execute(candidate_stmt)).all()
        ranked_rows: list[tuple[Job, Company, int, int]] = []
        for job, company in all_rows:
            exp_match = False
            if exp_lo is not None and exp_hi is not None and job.experience_min_years is not None:
                j_min = job.experience_min_years
                j_max = job.experience_max_years
                if j_min <= exp_hi and (j_max is None or j_max >= exp_lo):
                    exp_match = True
            role_match = cand_role != "Other" and job.normalized_role == cand_role

            if exp_lo is not None or cand_role != "Other":
                if exp_match and role_match:
                    tier = 3
                elif exp_match:
                    tier = 2
                elif role_match and job.experience_min_years is None:
                    tier = 1
                else:
                    continue
            else:
                tier = 1

            score = compute_match_score(shortlist_profile, job).match_score if shortlist_profile else 0
            matched_scores[job.id] = score
            ranked_rows.append((job, company, tier, score))

        if sort_by == "newest":
            ranked_rows.sort(
                key=lambda item: (
                    item[2],
                    item[3],
                    item[0].posted_at or item[0].last_seen_at,
                ),
                reverse=True,
            )

        total = len(ranked_rows)
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        rows = [(job, company) for job, company, _tier, _score in ranked_rows[offset : offset + page_size]]
    else:
        count_stmt = select(func.count(Job.id)).select_from(Job).join(Company).where(where_clause)
        total = int((await db.execute(count_stmt)).scalar_one() or 0)
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

        items_stmt = (
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(where_clause)
            .order_by(*order_clauses)
            .offset(offset)
            .limit(page_size)
        )
        rows = (await db.execute(items_stmt)).all()

    ref_rows = (
        await db.execute(
            select(ReferrerVerification.company_id, func.count(ReferrerVerification.id))
            .where(ReferrerVerification.verification_status == "approved")
            .group_by(ReferrerVerification.company_id)
        )
    ).all()
    ref_counts_by_company = {cid: int(cnt) for cid, cnt in ref_rows}

    insight_rows = (
        await db.execute(
            select(CompanyInsight.company_id, func.count(CompanyInsight.id))
            .where(CompanyInsight.is_approved.is_(True))
            .group_by(CompanyInsight.company_id)
        )
    ).all()
    insight_counts_by_company = {cid: int(cnt) for cid, cnt in insight_rows}

    return PaginatedJobsResponse(
        items=[
            _row_to_job_card(
                job,
                company,
                ref_counts_by_company.get(company.id, 0),
                matched_scores.get(job.id),
                insights_count=insight_counts_by_company.get(company.id, 0),
            )
            for job, company in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/facets", response_model=JobsFacetsResponse)
async def get_job_facets(
    posted_within_days: int = Query(default=30, ge=0, le=365),
    db: AsyncSession = Depends(get_db),
) -> JobsFacetsResponse:
    """Return live aggregated counts from PostgreSQL for sidebar filter checkboxes."""
    today_date = datetime.now(IST_ZONE).date()
    fresh_filters = [
        Job.is_active.is_(True),
        Job.source_type == "synced_portal",
        Job.is_walkin.is_(False),
    ]
    if posted_within_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=posted_within_days)
        fresh_filters.append(
            or_(
                Job.posted_at >= cutoff,
                and_(Job.posted_at.is_(None), Job.last_seen_at >= cutoff),
            )
        )
    fresh_clause = and_(*fresh_filters)

    company_rows = (
        await db.execute(
            select(
                Company.id,
                Company.name,
                Company.slug,
                Company.logo_url,
                func.count(Job.id).label("cnt"),
            )
            .join(
                Job,
                and_(Job.company_id == Company.id, fresh_clause),
                isouter=True,
            )
            .where(Company.is_active.is_(True))
            .group_by(Company.id)
            .order_by(func.count(Job.id).desc(), Company.name.asc())
        )
    ).all()

    ref_rows = (
        await db.execute(
            select(ReferrerVerification.company_id, func.count(ReferrerVerification.id))
            .where(ReferrerVerification.verification_status == "approved")
            .group_by(ReferrerVerification.company_id)
        )
    ).all()
    ref_counts_by_company = {cid: int(cnt) for cid, cnt in ref_rows}

    role_rows = (
        await db.execute(
            select(Job.normalized_role, func.count(Job.id).label("cnt"))
            .where(fresh_clause)
            .group_by(Job.normalized_role)
            .order_by(func.count(Job.id).desc(), Job.normalized_role.asc())
        )
    ).all()

    loc_subq = (
        select(func.unnest(Job.locations).label("city"))
        .where(fresh_clause)
        .subquery()
    )
    location_rows = (
        await db.execute(
            select(loc_subq.c.city, func.count().label("cnt"))
            .group_by(loc_subq.c.city)
            .order_by(func.count().desc(), loc_subq.c.city.asc())
        )
    ).all()

    workplace_rows = (
        await db.execute(
            select(Job.workplace_type, func.count(Job.id).label("cnt"))
            .where(fresh_clause)
            .group_by(Job.workplace_type)
            .order_by(func.count(Job.id).desc(), Job.workplace_type.asc())
        )
    ).all()

    skill_subq = (
        select(func.jsonb_array_elements_text(Job.skills).label("skill"))
        .where(fresh_clause)
        .subquery()
    )
    skill_rows = (
        await db.execute(
            select(skill_subq.c.skill, func.count().label("cnt"))
            .group_by(skill_subq.c.skill)
            .order_by(func.count().desc(), skill_subq.c.skill.asc())
            .limit(20)
        )
    ).all()

    walkin_count = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_active.is_(True),
                    Job.source_type == "synced_portal",
                    Job.is_walkin.is_(True),
                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
                )
            )
        ).scalar_one()
        or 0
    )

    return JobsFacetsResponse(
        companies=[
            CompanyFacetItem(
                name=name,
                slug=slug,
                count=int(cnt),
                verified_referrers_count=ref_counts_by_company.get(cid, 0),
                logo_url=logo_url,
            )
            for cid, name, slug, logo_url, cnt in company_rows
        ],
        roles=[
            RoleFacetItem(role=role, count=int(cnt))
            for role, cnt in role_rows
        ],
        locations=[
            LocationFacetItem(city=city, count=int(cnt))
            for city, cnt in location_rows
        ],
        workplace_types=[
            WorkplaceFacetItem(type=wp_type, count=int(cnt))
            for wp_type, cnt in workplace_rows
        ],
        top_skills=[
            SkillFacetItem(skill=skill, count=int(cnt))
            for skill, cnt in skill_rows
        ],
        walkin_count=walkin_count,
    )


@router.post("/inspect-url", response_model=InspectUrlResponse)
async def inspect_job_url(
    payload: InspectUrlRequest,
    _current_user: User = Depends(get_current_user),
) -> InspectUrlResponse:
    """Validate and best-effort extract title, location, and skills from a career URL."""
    result = await inspect_career_url(
        str(payload.apply_url),
        company_slug=payload.company_slug,
        company_name=payload.company_name,
    )
    return InspectUrlResponse(
        reachable=result.reachable,
        suggested_title=result.suggested_title,
        suggested_location=result.suggested_location,
        detected_skills=result.detected_skills or [],
        detected_job_id=result.detected_job_id,
        note=result.note,
    )


_QUAL_HEADING_RE = re.compile(
    r"^(?:minimum\s+qualifications?|basic\s+qualifications?|preferred\s+qualifications?|qualifications?|requirements?|what\s+you(?:'|’)?ll\s+bring|skills?\s+&\s+qualifications?)\s*:?\s*$",
    re.IGNORECASE,
)


def _clean_description_preserving_breaks(raw_desc: str | None) -> str:
    if not raw_desc or not raw_desc.strip():
        return ""
    import html as html_lib

    text = raw_desc.strip()
    for _ in range(2):
        unescaped = html_lib.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    if "<" in text and ">" in text:
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.find_all(["script", "style", "noscript"]):
            tag.decompose()
        for h in soup.find_all(["h1", "h2", "h3", "h4"]):
            h.insert_before("\n\n")
            h.insert_after("\n")
        for li in soup.find_all("li"):
            li.insert_before("\n• ")
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for blk in soup.find_all(["p", "div", "section", "ul", "ol"]):
            blk.insert_after("\n\n")
        text = html_lib.unescape(soup.get_text(" ", strip=False))
    text = text.replace("\x00", "").replace("\xa0", " ")
    text = re.sub(r"<[a-z/][^>]*$", "", text, flags=re.IGNORECASE)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out_lines: list[str] = []
    blank_run = 0
    for ln in lines:
        if ln == "•":
            continue
        if ln.startswith("• ") and ln[2:].strip() == "":
            continue
        if not ln:
            blank_run += 1
            if blank_run <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_run = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _split_description_and_qualifications(raw_desc: str | None) -> tuple[str, list[str]]:
    """Split clean job description prose from structured qualification bullets."""
    cleaned = _clean_description_preserving_breaks(raw_desc)
    if not cleaned:
        return "", []

    about_lines: list[str] = []
    qual_bullets: list[str] = []
    in_qual_section = False

    for line in cleaned.splitlines():
        stripped = line.strip()
        if _QUAL_HEADING_RE.match(stripped):
            in_qual_section = True
            continue
        if in_qual_section:
            if not stripped:
                continue
            if re.match(
                r"^(?:about\s+(?:the\s+)?(?:job|role|company|team)|responsibilities|key\s+responsibilities|what\s+you(?:'|’)?ll\s+do|benefits|perks|compensation|equal\s+opportunity|information\s+collected\s+and\s+processed|to\s+all\s+recruitment\s+agencies)\b",
                stripped,
                re.I,
            ):
                in_qual_section = False
                about_lines.append(stripped)
                continue
            bullet = re.sub(r"^(?:[-•*]|\d+[.)])\s*", "", stripped).strip()
            if len(bullet) >= 8 and bullet not in qual_bullets and len(qual_bullets) < 20:
                qual_bullets.append(bullet)
        else:
            about_lines.append(line)

    if not qual_bullets:
        for line in cleaned.splitlines():
            stripped = line.strip()
            if stripped.startswith(("-", "•", "*")):
                bullet = re.sub(r"^[-•*]\s*", "", stripped).strip()
                if (
                    len(bullet) >= 12
                    and re.search(
                        r"\b(?:bachelor|master|degree|years?|experience|proficien|knowledge|strong|familiar|hands[\s-]on)\b",
                        bullet,
                        re.I,
                    )
                    and bullet not in qual_bullets
                    and len(qual_bullets) < 6
                ):
                    qual_bullets.append(bullet)

    about_text = "\n".join(about_lines).strip() or cleaned
    return about_text, qual_bullets


@router.get("/lookup-for-checkout", response_model=CheckoutJobLookupOut)
async def lookup_job_for_checkout(
    orgName: str = Query(..., min_length=1, max_length=160),
    externalJobId: str = Query(..., min_length=1, max_length=160),
    db: AsyncSession = Depends(get_db),
) -> CheckoutJobLookupOut:
    """Resolve a verified active job by company name & external job ID (or UUID) for /referrals/checkout."""
    org_clean = orgName.strip()
    ext_clean = externalJobId.strip()

    company = (
        await db.execute(
            select(Company).where(
                or_(
                    func.lower(Company.name) == org_clean.lower(),
                    Company.slug == org_clean.lower(),
                )
            )
        )
    ).scalar_one_or_none()
    if company is None:
        company = (
            await db.execute(
                select(Company)
                .where(Company.name.ilike(f"%{org_clean}%"))
                .order_by(Company.active_jobs_count.desc(), Company.name.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Company '{org_clean}' not found.",
        )

    id_filters = [Job.external_job_id == ext_clean]
    try:
        parsed_uuid = UUID(ext_clean)
        id_filters.append(Job.id == parsed_uuid)
    except ValueError:
        pass

    job = (
        await db.execute(
            select(Job)
            .where(Job.company_id == company.id, or_(*id_filters))
            .order_by(Job.is_active.desc(), Job.last_seen_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Role '{ext_clean}' at {company.name} was not found.",
        )
    if not job.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This role has closed and is no longer accepting referrals.",
        )
    if job.is_walkin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walk-in drives are free community listings and do not require paid referral requests.",
        )

    needs_hydration = (
        is_placeholder_description(job.description)
        and bool(job.apply_url or company.career_portal_url)
        and should_attempt_hydration(job.id)
    )

    ref_cnt = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.company_id == company.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one()
        or 0
    )

    raw_desc = "" if is_placeholder_description(job.description) else job.description
    about_text, qualifications = _split_description_and_qualifications(raw_desc)
    min_exp = job.experience_min_years
    max_exp = job.experience_max_years
    exp_label = job.experience_label or (
        f"{min_exp}-{max_exp} yrs"
        if min_exp is not None and max_exp is not None
        else (f"{min_exp}+ yrs" if min_exp is not None else None)
    )
    posted_dt = job.posted_at or job.first_seen_at
    posted_formatted = posted_dt.strftime("%b %d, %Y") if posted_dt else None
    locs = list(job.locations or ["India"])
    formatted_loc = ", ".join(locs[:3]) + (f" (+{len(locs) - 3} more)" if len(locs) > 3 else "")

    from app.services.pro_service import tier_pricing

    default_tier_fee, _ = tier_pricing(getattr(company, "tier", "standard"))
    dynamic_fee = int(getattr(company, "referral_fee_inr", None) or default_tier_fee)
    referral_fee = round(float(dynamic_fee), 2)
    gst_rate = 0.18
    gst_amount = round(referral_fee * gst_rate, 2)
    platform_fee = 0.0
    total_payable = round(referral_fee + gst_amount + platform_fee, 2)

    logo_url = company.logo_url or (
        COMPANIES_BY_SLUG[company.slug].logo_url
        if company.slug in COMPANIES_BY_SLUG
        else None
    )

    return CheckoutJobLookupOut(
        id=job.id,
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        company_logo_url=logo_url,
        external_job_id=job.external_job_id,
        title=job.title,
        normalized_role=job.normalized_role,
        location=formatted_loc,
        locations=locs,
        work_mode=job.workplace_type or "Not Specified",
        employment_type="Full-time",
        posted_at=posted_formatted,
        min_experience_years=min_exp,
        max_experience_years=max_exp,
        experience_label=exp_label,
        description=about_text,
        required_skills=list(job.skills or []),
        qualifications=qualifications,
        source_url=job.apply_url or company.career_portal_url,
        referral_fee_inr=referral_fee,
        gst_rate=gst_rate,
        gst_amount_inr=gst_amount,
        platform_fee_inr=platform_fee,
        total_payable_inr=total_payable,
        is_referral_available=ref_cnt > 0,
        verified_referrers_count=ref_cnt,
        needs_description_hydration=needs_hydration,
    )


@router.post("/{job_id}/hydrate-description", response_model=HydrateDescriptionResponse)
async def hydrate_job_description_endpoint(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> HydrateDescriptionResponse:
    """Hydrate missing/placeholder job description on demand with strict 4s timeout & 24h failure cache."""
    job = (
        await db.execute(select(Job).where(Job.id == job_id))
    ).scalar_one_or_none()
    if job is None or not job.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active job not found")

    if not is_truncated_teaser_description(job):
        about_text, qualifications = _split_description_and_qualifications(job.description)
        min_exp = job.experience_min_years
        return HydrateDescriptionResponse(
            job_id=job.id,
            hydrated=True,
            description=about_text,
            required_skills=list(job.skills or []),
            qualifications=qualifications,
            min_experience_years=min_exp,
            experience_label=job.experience_label or (f"{min_exp}+ yrs" if min_exp is not None else None),
            cached_cooldown=False,
        )

    if not should_attempt_hydration(job.id):
        return HydrateDescriptionResponse(
            job_id=job.id,
            hydrated=False,
            description="",
            required_skills=list(job.skills or []),
            qualifications=[],
            min_experience_years=job.experience_min_years,
            experience_label=job.experience_label or (
                f"{job.experience_min_years}+ yrs"
                if job.experience_min_years is not None
                else None
            ),
            cached_cooldown=True,
        )

    mark_hydration_attempted(job.id)
    job = await hydrate_job_description(
        job,
        db,
        timeout_seconds=HYDRATION_TIMEOUT_SECONDS,
        commit=True,
    )

    if is_placeholder_description(job.description):
        return HydrateDescriptionResponse(
            job_id=job.id,
            hydrated=False,
            description="",
            required_skills=list(job.skills or []),
            qualifications=[],
            min_experience_years=job.experience_min_years,
            experience_label=job.experience_label or (
                f"{job.experience_min_years}+ yrs"
                if job.experience_min_years is not None
                else None
            ),
            cached_cooldown=False,
        )

    clear_hydration_cooldown(job.id)
    about_text, qualifications = _split_description_and_qualifications(job.description)
    min_exp = job.experience_min_years
    return HydrateDescriptionResponse(
        job_id=job.id,
        hydrated=True,
        description=about_text,
        required_skills=list(job.skills or []),
        qualifications=qualifications,
        min_experience_years=min_exp,
        experience_label=job.experience_label or (f"{min_exp}+ yrs" if min_exp is not None else None),
        cached_cooldown=False,
    )


@router.get("/{job_id}", response_model=JobDetailOut)
async def get_job_detail(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> JobDetailOut:
    """Return full details for a single verified job posting."""
    stmt = (
        select(Job, Company)
        .join(Company, Job.company_id == Company.id)
        .where(Job.id == job_id)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found")

    job, company = row
    ref_cnt = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.company_id == company.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one()
        or 0
    )
    insight_cnt = int(
        (
            await db.execute(
                select(func.count(CompanyInsight.id)).where(
                    CompanyInsight.company_id == company.id,
                    CompanyInsight.is_approved.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )
    raw_desc = "" if is_placeholder_description(job.description) else job.description
    about_text, qualifications = _split_description_and_qualifications(raw_desc)
    logo_url = company.logo_url or (
        COMPANIES_BY_SLUG[company.slug].logo_url
        if company.slug in COMPANIES_BY_SLUG
        else None
    )
    base = _row_to_job_card(job, company, ref_cnt, insights_count=insight_cnt)
    return JobDetailOut(
        **base.model_dump(),
        career_portal_url=company.career_portal_url,
        company_logo_url=logo_url,
        employment_type="Full-time",
        description=job.description,
        about_description=about_text,
        qualifications=qualifications,
        needs_description_hydration=is_truncated_teaser_description(job),
    )


class CommunityWalkinSubmitRequest(BaseModel):
    mode: str = Field(default="paste", description="'paste' or 'manual'")
    raw_post_text: str | None = Field(default=None, max_length=12000)
    company_name: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=300)
    walkin_date: date | None = None
    walkin_time_slot: str | None = Field(default=None, max_length=120)
    walkin_city: str | None = Field(default=None, max_length=100)
    walkin_venue: str | None = Field(default=None, max_length=1000)
    walkin_poc_details: str | None = Field(default=None, max_length=255)
    experience_range: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=80)
    documents_required: list[str] = Field(default_factory=list)
    source_post_url: str | None = Field(default=None, max_length=500)


class CommunityWalkinSubmitResponse(BaseModel):
    published: bool
    status: str
    message: str
    job: JobCardOut


@walkins_router.post("/submit", response_model=CommunityWalkinSubmitResponse, status_code=status.HTTP_201_CREATED)
async def submit_community_walkin(
    payload: CommunityWalkinSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CommunityWalkinSubmitResponse:
    """Allow logged-in candidates or verified referrers to share a physical India walk-in drive."""
    if payload.raw_post_text and payload.raw_post_text.strip():
        parsed = await parse_walkin_post_with_ai(
            payload.raw_post_text.strip(),
            source_post_url=payload.source_post_url,
            allow_undated_fallback=False,
        )
        company_name = parsed.company_name
        title = parsed.title
        w_date = parsed.walkin_date
        w_slot = parsed.walkin_time_slot
        w_city = parsed.walkin_city
        w_venue = parsed.walkin_venue
        w_poc = parsed.walkin_poc_details
        w_docs = parsed.walkin_documents_required
        exp_text = parsed.experience_label
        cat = classify_walkin_category(title, payload.raw_post_text, payload.category or parsed.category)
        raw_desc = payload.raw_post_text.strip()[:6000]
        check_text = payload.raw_post_text.strip()
    else:
        company_name = (payload.company_name or "").strip()
        title = (payload.title or "").strip()
        w_date = payload.walkin_date
        w_slot = (payload.walkin_time_slot or "10:00 AM - 3:00 PM IST").strip()
        w_city = (payload.walkin_city or "").strip()
        w_venue = (payload.walkin_venue or "").strip()
        w_poc = (payload.walkin_poc_details or "").strip() or None
        w_docs = [d.strip() for d in payload.documents_required if d and d.strip()] or list(DEFAULT_WALKIN_DOCUMENTS)
        exp_text = (payload.experience_range or "").strip() or None
        if not company_name or not title or not w_city or not w_venue or w_date is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide either a raw LinkedIn/walk-in post or complete company, title, date, city, and physical venue.",
            )
        check_text = f"{title}\nWalk-in Drive\nVenue: {w_venue}\nCity: {w_city}"
        cat = classify_walkin_category(title, check_text, payload.category)
        raw_desc = check_text

    valid_drive, reasons = is_valid_walkin_drive(
        title=title,
        raw_text=check_text,
        walkin_venue=w_venue,
        walkin_city=w_city,
        walkin_date=w_date,
    )
    if not valid_drive or w_date is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walk-in validation failed: " + "; ".join(reasons),
        )

    # Admins and approved verified referrers auto-publish; candidates enter moderation queue
    is_approved_referrer = bool(
        (
            await db.execute(
                select(ReferrerVerification.id).where(
                    ReferrerVerification.user_id == current_user.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one_or_none()
    )
    auto_publish = bool(current_user.is_admin or is_approved_referrer)

    company = await ensure_company(db, company_name)
    ext_id = (
        f"walkin-{company.slug}-{w_date.isoformat()}-"
        f"{hashlib.sha1(title.encode('utf-8')).hexdigest()[:8]}-{uuid4().hex[:4]}"
    )[:128]
    apply_url = (payload.source_post_url or "").strip() or company.career_portal_url

    job_row, _created = await normalize_and_upsert_job(
        db,
        RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=title,
            description=raw_desc,
            locations=[f"{w_city}, India"],
            workplace_type="On-site",
            raw_experience_text=exp_text,
            apply_url=apply_url,
            posted_at=datetime.now(timezone.utc).isoformat(),
            is_walkin=True,
            walkin_date=w_date,
            walkin_time_slot=w_slot,
            walkin_venue=w_venue,
            walkin_city=w_city,
            walkin_documents_required=w_docs,
            walkin_poc_details=w_poc,
            walkin_category=cat,
            source_post_url=(payload.source_post_url or "").strip()[:500] or None,
        ),
        company=company,
        source_type="community_walkin_verified" if auto_publish else "community_walkin_pending",
        submitted_by_user_id=current_user.id,
        is_active_override=auto_publish,
        review_status_override="approved" if auto_publish else "pending_review",
        commit=True,
    )

    msg = (
        "Drive verified and published live to /walk-ins."
        if auto_publish
        else "Drive validated and queued for quick Admin review before going live."
    )
    return CommunityWalkinSubmitResponse(
        published=auto_publish,
        status="published" if auto_publish else "pending_admin_review",
        message=msg,
        job=_row_to_job_card(job_row, company, 0),
    )


@walkins_router.get("", response_model=PaginatedJobsResponse)
async def list_public_walkins(
    q: str | None = Query(default=None, description="Search walk-ins by company, title, venue, or skills"),
    city: str | None = Query(default=None, description="Filter by Indian city or NCR"),
    category: str | None = Query(default=None, description="Filter by walk-in category"),
    exp_min: int | None = Query(default=None, ge=0, le=50),
    exp_max: int | None = Query(default=None, ge=0, le=50),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> PaginatedJobsResponse:
    """Return 100% free upcoming verified walk-in drives sorted by soonest walkin_date."""
    today_date = datetime.now(IST_ZONE).date()
    filters = [
        Job.is_active.is_(True),
        Job.is_walkin.is_(True),
        Job.review_status == "approved",
        Job.walkin_date.is_not(None),
        Job.walkin_date >= today_date,
    ]

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Job.title.ilike(pattern),
                Company.name.ilike(pattern),
                Job.walkin_venue.ilike(pattern),
                Job.walkin_city.ilike(pattern),
                cast(Job.skills, Text).ilike(pattern),
            )
        )

    if city and city.strip() and city.strip().lower() != "all cities":
        city_clean = city.strip().lower()
        if city_clean == "ncr":
            ncr_cities = ("gurugram", "gurgaon", "noida", "delhi", "new delhi", "ncr")
            filters.append(
                or_(
                    func.lower(Job.walkin_city).in_(ncr_cities),
                    Job.locations.overlap(["Gurugram", "Noida", "Delhi", "New Delhi"]),
                )
            )
        else:
            filters.append(
                or_(
                    func.lower(Job.walkin_city) == city_clean,
                    Job.locations.overlap([city.strip()]),
                )
            )

    if category and category.strip() and category.strip().lower() != "all categories":
        filters.append(func.lower(Job.walkin_category) == category.strip().lower())

    if exp_min is not None or exp_max is not None:
        filters.append(Job.experience_min_years.is_not(None))
        if exp_min is not None:
            filters.append(
                or_(
                    Job.experience_max_years.is_(None),
                    Job.experience_max_years >= exp_min,
                )
            )
        if exp_max is not None:
            filters.append(Job.experience_min_years <= exp_max)

    where_clause = and_(*filters)
    total = int(
        (
            await db.execute(
                select(func.count(Job.id)).select_from(Job).join(Company).where(where_clause)
            )
        ).scalar_one()
        or 0
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    offset = (page - 1) * page_size

    rows = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(where_clause)
            .order_by(Job.walkin_date.asc(), Job.posted_at.desc().nulls_last(), Company.name.asc())
            .offset(offset)
            .limit(page_size)
        )
    ).all()

    job_ids = [job.id for job, _company in rows]
    attendee_counts: dict[UUID, int] = {}
    user_attending_ids: set[UUID] = set()
    if job_ids:
        cnt_rows = (
            await db.execute(
                select(WalkinAttendee.job_id, func.count(WalkinAttendee.id))
                .where(WalkinAttendee.job_id.in_(job_ids))
                .group_by(WalkinAttendee.job_id)
            )
        ).all()
        attendee_counts = {jid: int(cnt) for jid, cnt in cnt_rows}
        if current_user is not None:
            user_rows = (
                await db.execute(
                    select(WalkinAttendee.job_id).where(
                        WalkinAttendee.job_id.in_(job_ids),
                        WalkinAttendee.user_id == current_user.id,
                    )
                )
            ).scalars().all()
            user_attending_ids = set(user_rows)

    return PaginatedJobsResponse(
        items=[
            _row_to_job_card(
                job,
                company,
                0,
                attendee_count=attendee_counts.get(job.id, 0),
                user_attending=job.id in user_attending_ids,
            )
            for job, company in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@walkins_router.get("/{job_id}", response_model=JobDetailOut)
async def get_public_walkin_detail(
    job_id: UUID,
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobDetailOut:
    """Return full details for a single upcoming walk-in drive."""
    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(
                Job.id == job_id,
                Job.is_walkin.is_(True),
                Job.review_status == "approved",
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Walk-in drive not found")
    job, company = row
    att_cnt = int(
        (
            await db.execute(
                select(func.count(WalkinAttendee.id)).where(WalkinAttendee.job_id == job.id)
            )
        ).scalar_one()
        or 0
    )
    is_attending = False
    if current_user is not None:
        is_attending = bool(
            (
                await db.execute(
                    select(WalkinAttendee.id).where(
                        WalkinAttendee.job_id == job.id,
                        WalkinAttendee.user_id == current_user.id,
                    )
                )
            ).scalar_one_or_none()
        )
    base = _row_to_job_card(
        job,
        company,
        0,
        attendee_count=att_cnt,
        user_attending=is_attending,
    )
    return JobDetailOut(
        **base.model_dump(),
        career_portal_url=company.career_portal_url,
        description=job.description,
    )


class WalkinAttendToggleResponse(BaseModel):
    job_id: UUID
    attendee_count: int
    user_attending: bool


@walkins_router.post("/{job_id}/attend", response_model=WalkinAttendToggleResponse)
async def toggle_walkin_attendance(
    job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WalkinAttendToggleResponse:
    """Toggle logged-in candidate attendance ('I'm Attending') on a free walk-in drive."""
    job_row = (
        await db.execute(
            select(Job.id).where(
                Job.id == job_id,
                Job.is_walkin.is_(True),
                Job.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if job_row is None:
        raise HTTPException(status_code=404, detail="Active walk-in drive not found")

    existing = (
        await db.execute(
            select(WalkinAttendee).where(
                WalkinAttendee.job_id == job_id,
                WalkinAttendee.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        await db.execute(delete(WalkinAttendee).where(WalkinAttendee.id == existing.id))
        user_attending = False
    else:
        db.add(WalkinAttendee(job_id=job_id, user_id=current_user.id))
        user_attending = True

    await db.commit()
    updated_count = int(
        (
            await db.execute(
                select(func.count(WalkinAttendee.id)).where(WalkinAttendee.job_id == job_id)
            )
        ).scalar_one()
        or 0
    )
    return WalkinAttendToggleResponse(
        job_id=job_id,
        attendee_count=updated_count,
        user_attending=user_attending,
    )


class CommunityWalkinSubmitRequest(BaseModel):
    mode: str = Field(default="paste", description="'paste' or 'manual'")
    raw_post_text: str | None = Field(default=None, max_length=12000)
    company_name: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=300)
    walkin_date: date | None = None
    walkin_time_slot: str | None = Field(default=None, max_length=120)
    walkin_city: str | None = Field(default=None, max_length=100)
    walkin_venue: str | None = Field(default=None, max_length=1000)
    walkin_poc_details: str | None = Field(default=None, max_length=255)
    experience_range: str | None = Field(default=None, max_length=64)
    category: str | None = Field(default=None, max_length=80)
    documents_required: list[str] = Field(default_factory=list)
    source_post_url: str | None = Field(default=None, max_length=500)


class CommunityWalkinSubmitResponse(BaseModel):
    published: bool
    status: str
    message: str
    job: JobCardOut


@walkins_router.post("/submit", response_model=CommunityWalkinSubmitResponse, status_code=status.HTTP_201_CREATED)
async def submit_community_walkin(
    payload: CommunityWalkinSubmitRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CommunityWalkinSubmitResponse:
    """Allow logged-in candidates or verified referrers to share a physical India walk-in drive."""
    if payload.raw_post_text and payload.raw_post_text.strip():
        parsed = await parse_walkin_post_with_ai(
            payload.raw_post_text.strip(),
            source_post_url=payload.source_post_url,
            allow_undated_fallback=False,
        )
        company_name = parsed.company_name
        title = parsed.title
        w_date = parsed.walkin_date
        w_slot = parsed.walkin_time_slot
        w_city = parsed.walkin_city
        w_venue = parsed.walkin_venue
        w_poc = parsed.walkin_poc_details
        w_docs = parsed.walkin_documents_required
        exp_text = parsed.experience_label
        cat = classify_walkin_category(title, payload.raw_post_text, payload.category or parsed.category)
        raw_desc = payload.raw_post_text.strip()[:6000]
        check_text = payload.raw_post_text.strip()
    else:
        company_name = (payload.company_name or "").strip()
        title = (payload.title or "").strip()
        w_date = payload.walkin_date
        w_slot = (payload.walkin_time_slot or "10:00 AM - 3:00 PM IST").strip()
        w_city = (payload.walkin_city or "").strip()
        w_venue = (payload.walkin_venue or "").strip()
        w_poc = (payload.walkin_poc_details or "").strip() or None
        w_docs = [d.strip() for d in payload.documents_required if d and d.strip()] or list(DEFAULT_WALKIN_DOCUMENTS)
        exp_text = (payload.experience_range or "").strip() or None
        if not company_name or not title or not w_city or not w_venue or w_date is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide either a raw LinkedIn/walk-in post or complete company, title, date, city, and physical venue.",
            )
        check_text = f"{title}\nWalk-in Drive\nVenue: {w_venue}\nCity: {w_city}"
        cat = classify_walkin_category(title, check_text, payload.category)
        raw_desc = check_text

    valid_drive, reasons = is_valid_walkin_drive(
        title=title,
        raw_text=check_text,
        walkin_venue=w_venue,
        walkin_city=w_city,
        walkin_date=w_date,
    )
    if not valid_drive or w_date is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walk-in validation failed: " + "; ".join(reasons),
        )

    # Admins and approved verified referrers auto-publish; candidates enter moderation queue
    is_approved_referrer = bool(
        (
            await db.execute(
                select(ReferrerVerification.id).where(
                    ReferrerVerification.user_id == current_user.id,
                    ReferrerVerification.verification_status == "approved",
                )
            )
        ).scalar_one_or_none()
    )
    auto_publish = bool(current_user.is_admin or is_approved_referrer)

    company = await ensure_company(db, company_name)
    ext_id = (
        f"walkin-{company.slug}-{w_date.isoformat()}-"
        f"{hashlib.sha1(title.encode('utf-8')).hexdigest()[:8]}-{uuid4().hex[:4]}"
    )[:128]
    apply_url = (payload.source_post_url or "").strip() or company.career_portal_url

    job_row, _created = await normalize_and_upsert_job(
        db,
        RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=title,
            description=raw_desc,
            locations=[f"{w_city}, India"],
            workplace_type="On-site",
            raw_experience_text=exp_text,
            apply_url=apply_url,
            posted_at=datetime.now(timezone.utc).isoformat(),
            is_walkin=True,
            walkin_date=w_date,
            walkin_time_slot=w_slot,
            walkin_venue=w_venue,
            walkin_city=w_city,
            walkin_documents_required=w_docs,
            walkin_poc_details=w_poc,
            walkin_category=cat,
            source_post_url=(payload.source_post_url or "").strip()[:500] or None,
        ),
        company=company,
        source_type="community_walkin_verified" if auto_publish else "community_walkin_pending",
        submitted_by_user_id=current_user.id,
        is_active_override=auto_publish,
        review_status_override="approved" if auto_publish else "pending_review",
        commit=True,
    )

    msg = (
        "Drive verified and published live to /walk-ins."
        if auto_publish
        else "Drive validated and queued for quick Admin review before going live."
    )
    return CommunityWalkinSubmitResponse(
        published=auto_publish,
        status="published" if auto_publish else "pending_admin_review",
        message=msg,
        job=_row_to_job_card(job_row, company, 0),
    )
