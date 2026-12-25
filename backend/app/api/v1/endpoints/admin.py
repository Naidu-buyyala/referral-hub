from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import require_admin
from app.config.companies_registry import (
    REGISTRY_JSON_PATH,
    ATSType,
    load_companies_registry,
)
from app.core.config import get_settings
from app.db.models import (
    Company,
    CompanyWaitlist,
    Job,
    PayoutLedger,
    ReferralProof,
    ReferralRequest,
    ReferrerVerification,
    ScoutDiscoveredSource,
    User,
)
from app.agents.base_scout import is_playwright_available
from app.agents.walkin_scout_agent import walkin_scout_agent
from app.services.waitlist_service import notify_company_waitlist
from app.core.timezone import IST_ZONE
from app.db.repository import ensure_company, sync_registry_to_db
from app.db.session import get_db
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.orchestrator import orchestrator
from app.fetchers.utils import normalize_india_locations, normalize_workplace_type, parse_date_to_iso
from app.fetchers.walkin_parser import DEFAULT_WALKIN_DOCUMENTS
from app.fetchers.walkin_scout import (
    ParsedWalkinDrive,
    extract_walkins_batch_with_gemini,
    is_valid_walkin_drive,
    parse_walkin_post_with_ai,
    split_bulk_walkin_posts,
    walkin_scout_service,
)
from app.schemas.job import (
    CompanyTelemetry,
    IngestResultPayload,
    JobCardOut,
    RawJobPosting,
    WorkplaceType,
)
from app.services.ats_sync_service import (
    ATS_SUPPORTED_TYPES,
    detect_ats_from_url,
    sync_company_jobs,
)
from app.services.job_ingestion_service import (
    _normalize_company_slug,
    normalize_and_upsert_batch,
    normalize_and_upsert_job,
    sync_registry_to_db,
)
from app.services.maintenance_service import run_job_retention_cleanup

router = APIRouter(
    prefix="/api/v1/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)
settings = get_settings()

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class AdminOverviewResponse(BaseModel):
    active_india_jobs_count: int
    active_walkins_count: int = 0
    total_companies: int
    active_companies_count: int
    open_escrow_requests: int
    pending_referrer_verifications: int
    pending_proofs_count: int
    saturday_payout_batch_total_inr: int
    ingestion_scope: str
    last_run_at: str | None = None


class AdminCompanyItem(BaseModel):
    id: UUID | None = None
    slug: str
    name: str
    tier: str
    ats_type: str
    ats_slug: str | None = None
    ats_board_token: str | None = None
    careers_url: str
    corporate_domains: list[str]
    active: bool
    brand_color: str = "#4F46E5"
    logo_url: str | None = None
    last_synced_at: datetime | None = None
    last_sync_status: str | None = None
    last_sync_message: str | None = None
    active_job_count: int = 0
    fetched: int = 0
    india_matched: int = 0
    new_inserted: int = 0
    updated: int = 0
    skipped_unchanged: int = 0
    archived: int = 0
    sync_status: str = "partial"
    latency_ms: int = 0
    error_message: str | None = None


class AdminAddAndSyncRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    careers_url: str = Field(..., min_length=4, max_length=512)
    ats_type: str | None = Field(default=None, max_length=30)
    ats_slug: str | None = Field(default=None, max_length=255)


class AdminCompanySyncResponse(BaseModel):
    company: AdminCompanyItem
    jobs_added: int = 0
    jobs_updated: int = 0
    jobs_closed: int = 0
    sync_error: str | None = None


class AdminCompaniesListResponse(BaseModel):
    ingestion_scope: str
    total: int
    limit: int
    offset: int
    companies: list[AdminCompanyItem]


class AdminCompanyUpsertRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    slug: str = Field(..., min_length=2, max_length=120)
    tier: Literal["top_25", "all_india"] = "all_india"
    ats_type: ATSType = "greenhouse"
    ats_board_token: str | None = None
    careers_url: str = ""
    corporate_domains: list[str] = Field(default_factory=list)
    active: bool = True
    brand_color: str = "#4F46E5"


class AdminCompanyPatchRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    active: bool | None = None
    tier: Literal["top_25", "all_india"] | None = None
    ats_type: ATSType | None = None
    ats_board_token: str | None = None
    careers_url: str | None = None
    corporate_domains: list[str] | None = None
    brand_color: str | None = None


class ScopeUpdateRequest(BaseModel):
    ingestion_scope: Literal["top_25", "all_india"]


class AdminReferrerItem(BaseModel):
    id: UUID
    user_id: UUID
    full_name: str
    account_email: str
    company_name: str
    company_slug: str
    work_email: str
    work_email_verified: bool
    department_or_title: str | None = None
    employee_tenure_years: float | None = None
    verification_status: str
    upi_id: str | None = None
    verified_at: datetime | None = None


class AdminReferrerRejectRequest(BaseModel):
    reason: str | None = None


def _read_registry_json() -> list[dict]:
    return json.loads(REGISTRY_JSON_PATH.read_text(encoding="utf-8"))


def _write_registry_json(items: list[dict]) -> None:
    REGISTRY_JSON_PATH.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")


def _update_env_ingestion_scope(new_scope: str) -> None:
    env_path = Path(__file__).resolve().parents[4] / ".env"
    if not env_path.exists():
        return
    lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = False
    out_lines: list[str] = []
    for line in lines:
        if line.startswith("INGESTION_SCOPE="):
            out_lines.append(f"INGESTION_SCOPE={new_scope}")
            updated = True
        else:
            out_lines.append(line)
    if not updated:
        out_lines.append(f"INGESTION_SCOPE={new_scope}")
    env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


@router.get("/overview", response_model=AdminOverviewResponse)
async def get_admin_overview(
    db: AsyncSession = Depends(get_db),
) -> AdminOverviewResponse:
    """Live platform KPI summary strictly restricted to admin users."""
    raw_registry = _read_registry_json()
    preview = orchestrator.get_preview()

    active_india_jobs = int(
        (
            await db.execute(select(func.count(Job.id)).where(Job.is_active.is_(True)))
        ).scalar_one()
        or 0
    )
    today_date = datetime.now(IST_ZONE).date()
    active_walkins_count = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_active.is_(True),
                    Job.is_walkin.is_(True),
                    Job.review_status == "approved",
                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
                )
            )
        ).scalar_one()
        or 0
    )
    total_db_companies = int((await db.execute(select(func.count(Company.id)))).scalar_one() or 0)
    active_db_companies = int(
        (await db.execute(select(func.count(Company.id)).where(Company.is_active.is_(True)))).scalar_one()
        or 0
    )
    open_escrow_requests = int(
        (
            await db.execute(
                select(func.count(ReferralRequest.id)).where(
                    ReferralRequest.status.in_(["open_for_referrers", "claimed_in_progress"])
                )
            )
        ).scalar_one()
        or 0
    )
    pending_verifs = int(
        (
            await db.execute(
                select(func.count(ReferrerVerification.id)).where(
                    ReferrerVerification.verification_status == "otp_verified_pending_admin"
                )
            )
        ).scalar_one()
        or 0
    )
    pending_proofs = int(
        (
            await db.execute(
                select(func.count(ReferralProof.id)).where(
                    ReferralProof.review_status == "pending_admin_review"
                )
            )
        ).scalar_one()
        or 0
    )
    sat_total = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(PayoutLedger.net_payout_inr), 0)).where(
                    PayoutLedger.payout_status == "scheduled_for_saturday"
                )
            )
        ).scalar_one()
        or 0
    )

    return AdminOverviewResponse(
        active_india_jobs_count=active_india_jobs,
        active_walkins_count=active_walkins_count,
        total_companies=max(len(raw_registry), total_db_companies),
        active_companies_count=max(
            sum(1 for item in raw_registry if item.get("active", True)),
            active_db_companies,
        ),
        open_escrow_requests=open_escrow_requests,
        pending_referrer_verifications=pending_verifs,
        pending_proofs_count=pending_proofs,
        saturday_payout_batch_total_inr=sat_total,
        ingestion_scope=settings.ingestion_scope,
        last_run_at=preview.last_run_at,
    )


@router.get("/companies", response_model=AdminCompaniesListResponse)
async def list_admin_companies(
    search: str | None = Query(default=None),
    status_filter: Literal["all", "active", "paused"] = Query(default="all"),
    has_active_jobs: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=250),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> AdminCompaniesListResponse:
    """Paginated admin view of all registry + auto-discovered companies."""
    raw_items = _read_registry_json()
    raw_by_slug = {str(item["slug"]).strip().lower(): item for item in raw_items}
    configs_by_slug = {
        c.slug: c
        for c in load_companies_registry(scope="all_india", include_inactive=True)
    }
    db_companies = (await db.execute(select(Company))).scalars().all()
    db_by_slug = {c.slug: c for c in db_companies}

    active_job_rows = (
        await db.execute(
            select(Job.company_id, func.count(Job.id))
            .where(Job.is_active.is_(True))
            .group_by(Job.company_id)
        )
    ).all()
    active_counts_by_cid = {cid: int(cnt) for cid, cnt in active_job_rows}

    preview = orchestrator.get_preview()
    telem_by_name = {t.company: t for t in preview.telemetry}

    all_slugs = list(dict.fromkeys([*raw_by_slug.keys(), *db_by_slug.keys()]))
    assembled: list[AdminCompanyItem] = []

    for slug in all_slugs:
        item = raw_by_slug.get(slug)
        db_comp = db_by_slug.get(slug)
        cfg = configs_by_slug.get(slug)
        name = str(item["name"]).strip() if item else (db_comp.name if db_comp else slug)
        is_active = bool(item.get("active", True)) if item else (bool(db_comp.is_active) if db_comp else True)
        t = telem_by_name.get(name)

        if status_filter == "active" and not is_active:
            continue
        if status_filter == "paused" and is_active:
            continue
        active_job_count = (
            active_counts_by_cid.get(db_comp.id, 0) if db_comp is not None else 0
        )
        if has_active_jobs and active_job_count <= 0:
            continue
        ats_type_val = (
            (db_comp.ats_type if db_comp and db_comp.ats_type else None)
            or (str(item.get("ats_type") or "ai_scout") if item else "manual")
        )
        ats_slug_val = (
            (db_comp.ats_slug if db_comp and db_comp.ats_slug else None)
            or (str(item.get("ats_board_token")) if item and item.get("ats_board_token") else None)
        )
        if search and search.strip():
            q = search.strip().lower()
            if (
                q not in name.lower()
                and q not in slug
                and q not in ats_type_val.lower()
                and q not in (ats_slug_val or "").lower()
            ):
                continue

        assembled.append(
            AdminCompanyItem(
                id=db_comp.id if db_comp else None,
                slug=slug,
                name=name,
                tier=str(item.get("tier") or "all_india") if item else "all_india",
                ats_type=ats_type_val,
                ats_slug=ats_slug_val,
                ats_board_token=ats_slug_val,
                careers_url=(
                    (db_comp.career_portal_url if db_comp and db_comp.career_portal_url else "")
                    or (str(item.get("careers_url") or "") if item else "")
                ),
                corporate_domains=(
                    [
                        str(d).strip().lower()
                        for d in (item.get("corporate_domains") or [])
                        if str(d).strip()
                    ]
                    if item
                    else []
                ),
                active=is_active,
                brand_color=str(item.get("brand_color") or "#4F46E5") if item else "#4F46E5",
                logo_url=cfg.logo_url if cfg else (db_comp.logo_url if db_comp else None),
                last_synced_at=db_comp.last_synced_at if db_comp else None,
                last_sync_status=(
                    db_comp.last_sync_status
                    if db_comp and db_comp.last_sync_status
                    else (t.status if t else "partial")
                ),
                last_sync_message=(
                    db_comp.last_sync_message
                    if db_comp and db_comp.last_sync_message
                    else (t.error_message if t else None)
                ),
                active_job_count=active_job_count,
                fetched=t.fetched if t else 0,
                india_matched=t.india_matched if t else 0,
                new_inserted=t.new_inserted if t else 0,
                updated=t.updated if t else 0,
                skipped_unchanged=t.skipped_unchanged if t else 0,
                archived=t.archived if t else 0,
                sync_status=(
                    db_comp.last_sync_status
                    if db_comp and db_comp.last_sync_status
                    else (t.status if t else ("success" if db_comp and db_comp.last_synced_at else "partial"))
                ),
                latency_ms=t.latency_ms if t else 0,
                error_message=(
                    db_comp.last_sync_message
                    if db_comp and db_comp.last_sync_message
                    else (t.error_message if t else None)
                ),
            )
        )

    # Surface recently synced / ATS-active companies first while keeping registry order for unsynced rows
    assembled.sort(
        key=lambda row: (
            0 if row.last_synced_at is not None else 1,
            -(row.last_synced_at.timestamp()) if row.last_synced_at is not None else 0.0,
        )
    )

    total = len(assembled)
    page_items = assembled[offset : offset + limit]
    return AdminCompaniesListResponse(
        ingestion_scope=settings.ingestion_scope,
        total=total,
        limit=limit,
        offset=offset,
        companies=page_items,
    )


@router.post("/companies", response_model=AdminCompanyItem, status_code=status.HTTP_201_CREATED)
async def upsert_admin_company(
    payload: AdminCompanyUpsertRequest,
    db: AsyncSession = Depends(get_db),
) -> AdminCompanyItem:
    """Add or update a company in `companies_registry.json` and PostgreSQL immediately."""
    slug = payload.slug.strip().lower()
    if not _SLUG_RE.match(slug):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Slug must contain lowercase letters, numbers, and hyphens only (e.g. 'stripe-india').",
        )

    if payload.ats_type != "ai_scout" and not (payload.ats_board_token or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"ats_board_token is required for ATS type '{payload.ats_type}'.",
        )

    items = _read_registry_json()
    existing_idx = next(
        (idx for idx, item in enumerate(items) if str(item.get("slug")).lower() == slug),
        None,
    )

    clean_domains = [
        d.strip().lower().lstrip("@") for d in payload.corporate_domains if d.strip()
    ]
    entry: dict = {
        "slug": slug,
        "name": payload.name.strip(),
        "tier": payload.tier,
        "ats_type": payload.ats_type,
        "ats_board_token": payload.ats_board_token.strip() if payload.ats_board_token else None,
        "careers_url": payload.careers_url.strip(),
        "corporate_domains": clean_domains,
        "active": payload.active,
        "brand_color": payload.brand_color.strip() or "#4F46E5",
        "logo_domain": clean_domains[0] if clean_domains else "",
    }
    if existing_idx is not None:
        prev = items[existing_idx]
        if prev.get("stage_a_provider"):
            entry["stage_a_provider"] = prev["stage_a_provider"]
        if prev.get("stage_a_config"):
            entry["stage_a_config"] = prev["stage_a_config"]
        items[existing_idx] = entry
    else:
        items.append(entry)

    _write_registry_json(items)
    orchestrator.refresh_registry()

    company_row = await ensure_company(db, entry["name"])
    company_row.name = entry["name"]
    if entry["careers_url"]:
        company_row.career_portal_url = entry["careers_url"]
    company_row.ats_type = str(entry["ats_type"])[:30]
    company_row.ats_slug = str(entry["ats_board_token"])[:255] if entry.get("ats_board_token") else None
    company_row.is_active = bool(entry["active"])
    await db.commit()
    await db.refresh(company_row)

    return AdminCompanyItem(
        id=company_row.id,
        slug=slug,
        name=entry["name"],
        tier=entry["tier"],
        ats_type=entry["ats_type"],
        ats_slug=company_row.ats_slug,
        ats_board_token=entry["ats_board_token"],
        careers_url=entry["careers_url"],
        corporate_domains=clean_domains,
        active=entry["active"],
        brand_color=entry["brand_color"],
        logo_url=company_row.logo_url,
        last_synced_at=company_row.last_synced_at,
        active_job_count=company_row.active_jobs_count,
    )


@router.patch("/companies/{slug}", response_model=AdminCompanyItem)
async def patch_admin_company(
    slug: str,
    payload: AdminCompanyPatchRequest,
    db: AsyncSession = Depends(get_db),
) -> AdminCompanyItem:
    """Toggle active status or edit ATS settings for a registered company."""
    clean_slug = slug.strip().lower()
    items = _read_registry_json()
    idx = next(
        (i for i, item in enumerate(items) if str(item.get("slug")).lower() == clean_slug),
        None,
    )
    if idx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found in registry")

    entry = dict(items[idx])
    if payload.name is not None and payload.name.strip():
        entry["name"] = payload.name.strip()
    if payload.active is not None:
        entry["active"] = payload.active
    if payload.tier is not None:
        entry["tier"] = payload.tier
    if payload.ats_type is not None:
        entry["ats_type"] = payload.ats_type
    if payload.ats_board_token is not None:
        entry["ats_board_token"] = payload.ats_board_token.strip() or None
    if payload.careers_url is not None:
        entry["careers_url"] = payload.careers_url.strip()
    if payload.corporate_domains is not None:
        entry["corporate_domains"] = [
            d.strip().lower().lstrip("@") for d in payload.corporate_domains if d.strip()
        ]
    if payload.brand_color is not None:
        entry["brand_color"] = payload.brand_color.strip() or "#4F46E5"

    items[idx] = entry
    _write_registry_json(items)
    orchestrator.refresh_registry()

    db_comp = (
        await db.execute(select(Company).where(Company.slug == clean_slug))
    ).scalar_one_or_none()
    if db_comp is not None:
        db_comp.name = str(entry["name"])
        if entry.get("careers_url"):
            db_comp.career_portal_url = str(entry["careers_url"])
        db_comp.is_active = bool(entry.get("active", True))
        await db.commit()
        await db.refresh(db_comp)

    return AdminCompanyItem(
        id=db_comp.id if db_comp else None,
        slug=clean_slug,
        name=str(entry["name"]),
        tier=str(entry.get("tier") or "all_india"),
        ats_type=str(entry.get("ats_type") or "ai_scout"),
        ats_slug=db_comp.ats_slug if db_comp else entry.get("ats_board_token"),
        ats_board_token=entry.get("ats_board_token"),
        careers_url=str(entry.get("careers_url") or ""),
        corporate_domains=list(entry.get("corporate_domains") or []),
        active=bool(entry.get("active", True)),
        brand_color=str(entry.get("brand_color") or "#4F46E5"),
        logo_url=db_comp.logo_url if db_comp else None,
        last_synced_at=db_comp.last_synced_at if db_comp else None,
        active_job_count=db_comp.active_jobs_count if db_comp else 0,
    )


def _db_company_to_admin_item(
    company_row: Company,
    *,
    sync_status: str = "partial",
    new_inserted: int = 0,
    updated: int = 0,
    archived: int = 0,
    india_matched: int = 0,
    error_message: str | None = None,
) -> AdminCompanyItem:
    eff_status = company_row.last_sync_status or sync_status
    eff_msg = error_message if error_message is not None else company_row.last_sync_message
    return AdminCompanyItem(
        id=company_row.id,
        slug=company_row.slug,
        name=company_row.name,
        tier="all_india",
        ats_type=company_row.ats_type or "manual",
        ats_slug=company_row.ats_slug,
        ats_board_token=company_row.ats_slug,
        careers_url=company_row.career_portal_url,
        corporate_domains=[],
        active=bool(company_row.is_active),
        brand_color="#4F46E5",
        logo_url=company_row.logo_url,
        last_synced_at=company_row.last_synced_at,
        last_sync_status=eff_status,
        last_sync_message=eff_msg,
        active_job_count=int(company_row.active_jobs_count or 0),
        india_matched=india_matched,
        new_inserted=new_inserted,
        updated=updated,
        archived=archived,
        sync_status=eff_status,
        error_message=eff_msg,
    )


def _upsert_registry_json_company(
    *,
    slug: str,
    name: str,
    ats_type: str,
    ats_slug: str | None,
    careers_url: str,
) -> None:
    try:
        items = _read_registry_json()
    except Exception:
        return
    idx = next(
        (i for i, item in enumerate(items) if str(item.get("slug") or "").lower() == slug),
        None,
    )
    registry_ats = ats_type if ats_type in {"greenhouse", "lever", "ashby", "smartrecruiters", "workable"} else "ai_scout"
    if idx is not None:
        entry = dict(items[idx])
        entry["name"] = name
        if careers_url:
            entry["careers_url"] = careers_url
        if registry_ats != "ai_scout":
            entry["ats_type"] = registry_ats
            entry["ats_board_token"] = ats_slug
        entry["active"] = True
        items[idx] = entry
    else:
        items.append(
            {
                "slug": slug,
                "name": name,
                "tier": "all_india",
                "ats_type": registry_ats,
                "ats_board_token": ats_slug,
                "careers_url": careers_url,
                "corporate_domains": [],
                "active": True,
                "brand_color": "#4F46E5",
                "logo_domain": "",
            }
        )
    _write_registry_json(items)
    orchestrator.refresh_registry()


@router.post("/companies/add-and-sync", response_model=AdminCompanySyncResponse)
async def add_and_sync_company(
    payload: AdminAddAndSyncRequest,
    db: AsyncSession = Depends(get_db),
) -> AdminCompanySyncResponse:
    """Create or update a company with auto-detected ATS config and sync India jobs immediately."""
    clean_name = payload.name.strip()
    clean_url = payload.careers_url.strip()
    if not clean_name or not clean_url:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both Company Name and Careers URL are required.",
        )

    detected_type, detected_slug = detect_ats_from_url(
        clean_url,
        ats_type_override=payload.ats_type,
        ats_slug_override=payload.ats_slug,
    )
    if detected_type not in ATS_SUPPORTED_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported ats_type '{detected_type}'.",
        )
    if detected_type not in {"manual", "amazon"} and not detected_slug:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not extract an ATS board slug for '{detected_type}' from URL. Please supply ats_slug explicitly.",
        )

    comp_slug = _normalize_company_slug(clean_name)
    company_row = (
        await db.execute(
            select(Company).where(
                or_(
                    Company.slug == comp_slug,
                    func.lower(Company.name) == clean_name.lower(),
                )
            )
        )
    ).scalar_one_or_none()

    if company_row is None:
        company_row = Company(
            name=clean_name,
            slug=comp_slug,
            career_portal_url=clean_url,
            ats_type=detected_type[:30],
            ats_slug=detected_slug[:255] if detected_slug else None,
            active_jobs_count=0,
            is_active=True,
        )
        db.add(company_row)
    else:
        company_row.name = clean_name
        company_row.career_portal_url = clean_url
        company_row.ats_type = detected_type[:30]
        company_row.ats_slug = detected_slug[:255] if detected_slug else None
        company_row.is_active = True

    await db.commit()
    await db.refresh(company_row)

    _upsert_registry_json_company(
        slug=company_row.slug,
        name=company_row.name,
        ats_type=detected_type,
        ats_slug=company_row.ats_slug,
        careers_url=clean_url,
    )

    try:
        res = await sync_company_jobs(company_row, db)
    except Exception as exc:
        await db.rollback()
        await db.refresh(company_row)
        return AdminCompanySyncResponse(
            company=_db_company_to_admin_item(
                company_row,
                sync_status="error",
                error_message=str(exc)[:300],
            ),
            jobs_added=0,
            jobs_updated=0,
            jobs_closed=0,
            sync_error=str(exc)[:300],
        )

    return AdminCompanySyncResponse(
        company=_db_company_to_admin_item(
            res.company,
            sync_status="success" if res.jobs_fetched > 0 or detected_type == "manual" else "partial",
            new_inserted=res.jobs_added,
            updated=res.jobs_updated,
            archived=res.jobs_closed,
            india_matched=res.jobs_fetched,
        ),
        jobs_added=res.jobs_added,
        jobs_updated=res.jobs_updated,
        jobs_closed=res.jobs_closed,
        sync_error=None,
    )


@router.post("/companies/{company_id}/sync", response_model=AdminCompanySyncResponse)
async def sync_single_company(
    company_id: str,
    db: AsyncSession = Depends(get_db),
) -> AdminCompanySyncResponse:
    """Re-sync a single company on demand via its UUID or slug."""
    raw_id = company_id.strip()
    company_row: Company | None = None

    try:
        parsed_uuid = UUID(raw_id)
        company_row = (
            await db.execute(select(Company).where(Company.id == parsed_uuid))
        ).scalar_one_or_none()
    except ValueError:
        company_row = None

    if company_row is None:
        company_row = (
            await db.execute(select(Company).where(Company.slug == raw_id.lower()))
        ).scalar_one_or_none()

    if company_row is None:
        # Check registry by slug and materialize company row if needed
        cfg = next(
            (c for c in load_companies_registry(scope="all_india", include_inactive=True) if c.slug == raw_id.lower()),
            None,
        )
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Company not found.",
            )
        company_row = await ensure_company(db, cfg.name)
        company_row.ats_type = (
            "amazon"
            if cfg.slug == "amazon"
            else ("workday" if cfg.stage_a_provider == "workday" else cfg.ats_type)
        )
        company_row.ats_slug = (
            "amazon"
            if cfg.slug == "amazon"
            else (
                f"{cfg.stage_a_config.get('tenant')}/{cfg.stage_a_config.get('site')}"
                if cfg.stage_a_provider == "workday"
                and cfg.stage_a_config.get("tenant")
                and cfg.stage_a_config.get("site")
                else cfg.ats_board_token
            )
        )
        await db.commit()
        await db.refresh(company_row)

    # Resolve ATS config from company row or registry/URL
    eff_type = (company_row.ats_type or "").strip().lower()
    if not eff_type or eff_type == "ai_scout":
        det_type, det_slug = detect_ats_from_url(company_row.career_portal_url or "")
        if det_type != "manual":
            eff_type = det_type
            company_row.ats_type = det_type[:30]
            if not company_row.ats_slug and det_slug:
                company_row.ats_slug = det_slug[:255]
            await db.commit()

    if eff_type in {"greenhouse", "lever", "smartrecruiters", "ashby", "workday", "amazon"}:
        try:
            res = await sync_company_jobs(company_row, db)
            return AdminCompanySyncResponse(
                company=_db_company_to_admin_item(
                    res.company,
                    sync_status="success" if res.jobs_fetched > 0 else "partial",
                    new_inserted=res.jobs_added,
                    updated=res.jobs_updated,
                    archived=res.jobs_closed,
                    india_matched=res.jobs_fetched,
                ),
                jobs_added=res.jobs_added,
                jobs_updated=res.jobs_updated,
                jobs_closed=res.jobs_closed,
                sync_error=None,
            )
        except Exception as exc:
            await db.rollback()
            await db.refresh(company_row)
            return AdminCompanySyncResponse(
                company=_db_company_to_admin_item(
                    company_row,
                    sync_status="error",
                    error_message=str(exc)[:300],
                ),
                jobs_added=0,
                jobs_updated=0,
                jobs_closed=0,
                sync_error=str(exc)[:300],
            )

    # Fallback to orchestrator for ai_scout / custom companies
    ingest_res = await orchestrator.run_ingestion(
        limit_per_company=250,
        company_slug=company_row.slug,
        scope="all_india",
    )
    await db.refresh(company_row)
    summary = ingest_res.sync_summary
    t_match = next(
        (t for t in ingest_res.telemetry if t.company.lower() == company_row.name.lower()),
        None,
    )
    resolved_status = (
        (t_match.status if t_match else None)
        or company_row.last_sync_status
        or ("success" if company_row.active_jobs_count > 0 else "partial")
    )
    resolved_msg = (
        (t_match.error_message if t_match else None)
        or company_row.last_sync_message
    )
    return AdminCompanySyncResponse(
        company=_db_company_to_admin_item(
            company_row,
            sync_status=resolved_status,
            new_inserted=summary.inserted if summary else 0,
            updated=summary.updated if summary else 0,
            archived=summary.marked_inactive if summary else 0,
            india_matched=ingest_res.total_jobs,
            error_message=resolved_msg,
        ),
        jobs_added=summary.inserted if summary else 0,
        jobs_updated=summary.updated if summary else 0,
        jobs_closed=summary.marked_inactive if summary else 0,
        sync_error=resolved_msg if resolved_status == "error" else None,
    )


@router.patch("/settings/scope")
async def update_ingestion_scope(payload: ScopeUpdateRequest) -> dict[str, str]:
    """Switch active INGESTION_SCOPE between 'top_25' and 'all_india'."""
    settings.ingestion_scope = payload.ingestion_scope
    _update_env_ingestion_scope(payload.ingestion_scope)
    orchestrator.refresh_registry()
    return {"ingestion_scope": settings.ingestion_scope}


@router.post("/sync-jobs")
async def admin_sync_jobs(
    background_tasks: BackgroundTasks,
    limit_per_company: int = Query(default=250, ge=0, le=500),
    mark_missing_inactive: bool | None = Query(default=None),
    company_slug: str | None = Query(default=None),
    scope: Literal["top_25", "all_india"] | None = Query(default=None),
    background: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Admin-only trigger for scoped or single-company ingestion (supports BackgroundTasks)."""
    await sync_registry_to_db(db)
    if background:
        active_scope = (scope or settings.ingestion_scope or "all_india").strip().lower()
        scoped_count = 1 if company_slug else len(load_companies_registry(scope=active_scope))
        if orchestrator.get_sync_status().get("status") == "running":
            return orchestrator.get_sync_status()
        status_snapshot = orchestrator.mark_sync_queued(total_companies=scoped_count)
        background_tasks.add_task(
            orchestrator.run_ingestion,
            limit_per_company=limit_per_company,
            mark_missing_inactive=mark_missing_inactive,
            company_slug=company_slug,
            scope=scope,
        )
        return status_snapshot

    return await orchestrator.run_ingestion(
        limit_per_company=limit_per_company,
        mark_missing_inactive=mark_missing_inactive,
        company_slug=company_slug,
        scope=scope,
    )


@router.get("/sync-status")
async def admin_sync_status() -> dict[str, Any]:
    """Return live progress for background ingestion runs."""
    return orchestrator.get_sync_status()


@router.post("/import-jobs-bulk")
async def admin_import_jobs_bulk(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Bulk-ingest JSON or CSV India job feeds through the central normalization & 1,000-row batch gate."""
    content_type = (request.headers.get("content-type") or "").lower()
    raw_records: list[dict[str, Any]] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attach a CSV or JSON file in form field 'file'.",
            )
        raw_bytes = await upload.read()
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        filename = str(getattr(upload, "filename", "") or "").lower()
        if filename.endswith(".json"):
            parsed_json = json.loads(text)
            raw_records = parsed_json if isinstance(parsed_json, list) else parsed_json.get("jobs", [])
        else:
            reader = csv.DictReader(io.StringIO(text))
            raw_records = [dict(row) for row in reader]
    else:
        body = await request.json()
        raw_records = body if isinstance(body, list) else body.get("jobs", [])

    if not raw_records:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No job records provided.",
        )

    raw_postings: list[RawJobPosting] = []
    companies_seen: set[str] = set()

    for row in raw_records:
        company_name = str(row.get("company_name") or row.get("company") or "").strip()
        title = str(row.get("title") or "").strip()
        ext_id = str(row.get("external_job_id") or row.get("job_id") or "").strip()
        apply_url = str(row.get("apply_url") or row.get("url") or "").strip()
        if not company_name or not title or not ext_id or not apply_url:
            continue

        raw_locs = row.get("locations") or row.get("location") or "India"
        loc_list = (
            [str(x).strip() for x in raw_locs if str(x).strip()]
            if isinstance(raw_locs, list)
            else [s.strip() for s in str(raw_locs).split(";") if s.strip()]
        )
        if not loc_list:
            loc_list = ["India"]
        if not any(is_india_or_india_remote(loc) for loc in loc_list):
            continue

        raw_skills = row.get("skills") or row.get("skills_hint") or []
        skills_list = (
            [str(s).strip() for s in raw_skills if str(s).strip()]
            if isinstance(raw_skills, list)
            else [s.strip() for s in str(raw_skills).split(",") if s.strip()]
        )

        companies_seen.add(company_name)
        raw_postings.append(
            RawJobPosting(
                external_job_id=ext_id[:128],
                company_name=company_name[:120],
                title=title[:512],
                description=str(row.get("description") or "")[:6000] or None,
                locations=normalize_india_locations(loc_list, filter_to_india=True) or ["India"],
                workplace_type=normalize_workplace_type(str(row.get("workplace_type") or ""), title, *loc_list),
                raw_experience_text=str(row.get("experience_range") or row.get("raw_experience_text") or "") or None,
                skills_hint=skills_list,
                apply_url=apply_url,
                posted_at=parse_date_to_iso(row.get("posted_at")),
            )
        )

    telemetry = [
        CompanyTelemetry(
            company=c_name,
            status="success",
            jobs_fetched=sum(1 for j in raw_postings if j.company_name == c_name),
            fetched=sum(1 for j in raw_postings if j.company_name == c_name),
            india_matched=sum(1 for j in raw_postings if j.company_name == c_name),
        )
        for c_name in sorted(companies_seen)
    ]

    summary = await normalize_and_upsert_batch(session=db, jobs=raw_postings, telemetry=telemetry)
    return {
        "total_submitted": len(raw_records),
        "india_matched_imported": len(raw_postings),
        "sync_summary": summary.model_dump(),
    }


@router.post("/import-companies-bulk")
async def admin_import_companies_bulk(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Bulk-import companies via CSV/JSON file or text, upsert registry + DB, and optionally sync."""
    content_type = (request.headers.get("content-type") or "").lower()
    raw_records: list[dict[str, Any]] = []
    trigger_sync = False

    if "multipart/form-data" in content_type:
        form = await request.form()
        trigger_sync = str(form.get("trigger_sync") or "").strip().lower() in ("1", "true", "yes")
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Attach a CSV or JSON file in form field 'file'.",
            )
        raw_bytes = await upload.read()
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        filename = str(getattr(upload, "filename", "") or "").lower()
        if filename.endswith(".json") or text.lstrip().startswith(("[", "{")):
            parsed_json = json.loads(text)
            raw_records = (
                parsed_json if isinstance(parsed_json, list) else parsed_json.get("companies", [])
            )
        else:
            reader = csv.DictReader(io.StringIO(text))
            raw_records = [dict(row) for row in reader]
    else:
        body = await request.json()
        if isinstance(body, list):
            raw_records = body
        elif isinstance(body, dict):
            trigger_sync = bool(body.get("trigger_sync", False))
            if isinstance(body.get("companies"), list):
                raw_records = body["companies"]
            elif isinstance(body.get("csv"), str) and body["csv"].strip():
                reader = csv.DictReader(io.StringIO(body["csv"]))
                raw_records = [dict(row) for row in reader]

    if not raw_records:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No company records provided.",
        )

    valid_ats = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "ai_scout"}
    existing_items = _read_registry_json()
    by_slug: dict[str, dict[str, Any]] = {
        str(item["slug"]).strip().lower(): item for item in existing_items if item.get("slug")
    }
    by_name: dict[str, str] = {
        str(item["name"]).strip().lower(): str(item["slug"]).strip().lower()
        for item in existing_items
        if item.get("name") and item.get("slug")
    }

    inserted_registry = 0
    updated_registry = 0
    skipped = 0

    for row in raw_records:
        name = str(row.get("name") or row.get("company_name") or row.get("company") or "").strip()
        if not name:
            skipped += 1
            continue
        raw_slug = str(row.get("slug") or "").strip().lower()
        slug = re.sub(r"[^a-z0-9]+", "-", raw_slug or name.lower()).strip("-")[:120]
        if not slug:
            skipped += 1
            continue

        # Reuse existing slug if name already exists under another slug
        if name.lower() in by_name and by_name[name.lower()] != slug:
            slug = by_name[name.lower()]

        ats_type = str(row.get("ats_type") or row.get("ats_provider") or "ai_scout").strip().lower()
        if ats_type not in valid_ats:
            ats_type = "ai_scout"

        ats_token = str(row.get("ats_board_token") or row.get("board_token") or "").strip() or None
        careers_url = str(
            row.get("careers_url") or row.get("career_portal_url") or row.get("url") or ""
        ).strip()
        raw_domains = row.get("corporate_domains") or row.get("domains") or row.get("domain") or []
        if isinstance(raw_domains, list):
            domains = [str(d).strip().lower() for d in raw_domains if str(d).strip()]
        else:
            domains = [
                d.strip().lower()
                for d in re.split(r"[,;\s]+", str(raw_domains))
                if d.strip()
            ]
        if not careers_url and domains:
            careers_url = f"https://{domains[0]}/careers"
        if not careers_url:
            careers_url = f"https://www.google.com/search?q={slug}+careers"

        active_val = row.get("active", True)
        if isinstance(active_val, str):
            active_flag = active_val.strip().lower() not in ("0", "false", "no", "paused")
        else:
            active_flag = bool(active_val)

        entry = {
            "slug": slug,
            "name": name[:120],
            "tier": str(row.get("tier") or "all_india").strip().lower() or "all_india",
            "ats_type": ats_type,
            "ats_board_token": ats_token,
            "careers_url": careers_url[:500],
            "corporate_domains": domains,
            "active": active_flag,
            "brand_color": str(row.get("brand_color") or "#4F46E5").strip() or "#4F46E5",
        }
        if slug in by_slug:
            updated_registry += 1
        else:
            inserted_registry += 1
        by_slug[slug] = entry
        by_name[name.lower()] = slug

    _write_registry_json(list(by_slug.values()))
    orchestrator.refresh_registry()
    synced_db_count = await sync_registry_to_db(db)

    sync_started = False
    if trigger_sync and orchestrator.get_sync_status().get("status") != "running":
        orchestrator.mark_sync_queued(total_companies=len(by_slug))
        background_tasks.add_task(
            orchestrator.run_ingestion,
            limit_per_company=250,
            scope=settings.ingestion_scope,
        )
        sync_started = True

    return {
        "total_submitted": len(raw_records),
        "inserted_registry": inserted_registry,
        "updated_registry": updated_registry,
        "skipped": skipped,
        "total_companies_in_db": synced_db_count,
        "sync_started": sync_started,
    }


class AdminWalkinDriveCreateRequest(BaseModel):
    company_slug: str | None = None
    company_name: str = Field(..., min_length=2, max_length=120)
    title: str = Field(..., min_length=3, max_length=300)
    experience_range: str | None = Field(default=None, max_length=64)
    walkin_date: date
    walkin_time_slot: str = Field(..., min_length=3, max_length=120)
    walkin_venue: str = Field(..., min_length=5, max_length=1000)
    walkin_city: str = Field(..., min_length=2, max_length=100)
    walkin_poc_details: str | None = Field(default=None, max_length=255)
    walkin_documents_required: list[str] = Field(
        default_factory=lambda: list(DEFAULT_WALKIN_DOCUMENTS)
    )
    apply_url: str | None = Field(default=None, max_length=1000)
    source_post_url: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=6000)
    workplace_type: WorkplaceType = "On-site"


@router.post("/walkin-drives", response_model=JobCardOut, status_code=status.HTTP_201_CREATED)
async def admin_create_walkin_drive(
    payload: AdminWalkinDriveCreateRequest,
    db: AsyncSession = Depends(get_db),
) -> JobCardOut:
    """Publish a verified upcoming walk-in interview drive into PostgreSQL."""
    today_date = datetime.now(IST_ZONE).date()
    if payload.walkin_date < today_date:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Walk-in drive date cannot be in the past.",
        )
    valid_drive, reasons = is_valid_walkin_drive(
        title=payload.title.strip(),
        raw_text=f"{payload.title}\n{payload.description or ''}\nwalk-in drive",
        walkin_venue=payload.walkin_venue,
        walkin_city=payload.walkin_city,
        walkin_date=payload.walkin_date,
    )
    if not valid_drive:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="; ".join(reasons),
        )

    company = None
    if payload.company_slug and payload.company_slug.strip():
        company = (
            await db.execute(
                select(Company).where(Company.slug == payload.company_slug.strip().lower())
            )
        ).scalar_one_or_none()
    if company is None:
        company = await ensure_company(db, payload.company_name.strip())

    clean_city = payload.walkin_city.strip()
    docs = [d.strip() for d in payload.walkin_documents_required if d and d.strip()]
    if not docs:
        docs = list(DEFAULT_WALKIN_DOCUMENTS)

    ext_id = f"walkin-{company.slug}-{payload.walkin_date.isoformat()}-{uuid4().hex[:6]}"
    apply_url = (payload.apply_url or "").strip() or company.career_portal_url
    desc_parts = [
        payload.description.strip() if payload.description else "",
        f"Walk-in Drive Venue: {payload.walkin_venue.strip()}",
        f"Drive Time Slot: {payload.walkin_time_slot.strip()}",
    ]
    if payload.walkin_poc_details and payload.walkin_poc_details.strip():
        desc_parts.append(f"POC / Reference: {payload.walkin_poc_details.strip()}")
    combined_desc = "\n".join(p for p in desc_parts if p)

    job_row, _created = await normalize_and_upsert_job(
        db,
        RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=payload.title.strip(),
            description=combined_desc,
            locations=[f"{clean_city}, India"],
            workplace_type=payload.workplace_type,
            raw_experience_text=(payload.experience_range or "").strip() or None,
            apply_url=apply_url,
            posted_at=datetime.now(timezone.utc).isoformat(),
            is_walkin=True,
            walkin_date=payload.walkin_date,
            walkin_time_slot=payload.walkin_time_slot.strip(),
            walkin_venue=payload.walkin_venue.strip(),
            walkin_city=clean_city,
            walkin_documents_required=docs,
            walkin_poc_details=(payload.walkin_poc_details or "").strip() or None,
            source_post_url=(payload.source_post_url or "").strip()[:500] or None,
        ),
        company=company,
        source_type="synced_portal",
        commit=True,
    )

    from app.db.models import ReferrerVerification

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

    return JobCardOut(
        id=job_row.id,
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        verified_referrers_count=ref_cnt,
        external_job_id=job_row.external_job_id,
        title=job_row.title,
        normalized_role=job_row.normalized_role,
        seniority_level=job_row.seniority_level,
        locations=job_row.locations or [],
        workplace_type=job_row.workplace_type,
        experience_min_years=job_row.experience_min_years,
        experience_max_years=job_row.experience_max_years,
        experience_label=job_row.experience_label,
        skills=job_row.skills or [],
        apply_url=job_row.apply_url,
        posted_at=job_row.posted_at,
        first_seen_at=job_row.first_seen_at,
        last_seen_at=job_row.last_seen_at,
        is_active=job_row.is_active,
        is_walkin=bool(job_row.is_walkin),
        walkin_date=job_row.walkin_date,
        walkin_time_slot=job_row.walkin_time_slot,
        walkin_venue=job_row.walkin_venue,
        walkin_city=job_row.walkin_city,
        walkin_documents_required=job_row.walkin_documents_required,
        walkin_poc_details=job_row.walkin_poc_details,
        walkin_category=job_row.walkin_category,
        source_post_url=job_row.source_post_url,
        review_status=job_row.review_status,
    )


def _job_to_card_out(job_row: Job, company: Company, ref_cnt: int = 0) -> JobCardOut:
    return JobCardOut(
        id=job_row.id,
        company_id=company.id,
        company_name=company.name,
        company_slug=company.slug,
        verified_referrers_count=ref_cnt,
        external_job_id=job_row.external_job_id,
        title=job_row.title,
        normalized_role=job_row.normalized_role,
        seniority_level=job_row.seniority_level,
        locations=job_row.locations or [],
        workplace_type=job_row.workplace_type,
        experience_min_years=job_row.experience_min_years,
        experience_max_years=job_row.experience_max_years,
        experience_label=job_row.experience_label,
        skills=job_row.skills or [],
        apply_url=job_row.apply_url,
        posted_at=job_row.posted_at,
        first_seen_at=job_row.first_seen_at,
        last_seen_at=job_row.last_seen_at,
        is_active=job_row.is_active,
        is_walkin=bool(job_row.is_walkin),
        walkin_date=job_row.walkin_date,
        walkin_time_slot=job_row.walkin_time_slot,
        walkin_venue=job_row.walkin_venue,
        walkin_city=job_row.walkin_city,
        walkin_documents_required=job_row.walkin_documents_required,
        walkin_poc_details=job_row.walkin_poc_details,
        walkin_category=job_row.walkin_category,
        source_post_url=job_row.source_post_url,
        review_status=job_row.review_status,
    )


@router.get("/walkin-drives", response_model=list[JobCardOut])
async def admin_list_walkin_drives(
    include_archived: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> list[JobCardOut]:
    """List upcoming walk-in drives + pending moderation walk-ins."""
    today_date = datetime.now(IST_ZONE).date()
    stmt = (
        select(Job, Company)
        .join(Company, Job.company_id == Company.id)
        .where(Job.is_walkin.is_(True))
    )
    if not include_archived:
        stmt = stmt.where(
            or_(
                Job.is_active.is_(True),
                Job.source_type == "community_walkin_pending",
                Job.review_status == "pending_review",
            ),
            or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
        )
    stmt = stmt.order_by(
        Job.review_status.desc(),
        Job.is_active.asc(),
        Job.walkin_date.asc().nulls_last(),
        Job.first_seen_at.desc(),
    ).limit(200)
    rows = (await db.execute(stmt)).all()
    return [_job_to_card_out(j, c) for j, c in rows]


@router.post("/walkins/{job_id}/approve", response_model=JobCardOut)
@router.patch("/walkins/{job_id}/approve", response_model=JobCardOut)
@router.patch("/walkin-drives/{job_id}/approve", response_model=JobCardOut)
async def admin_approve_walkin_drive(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> JobCardOut:
    """Approve and publish a pending walk-in drive to the public /walk-ins feed."""
    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == job_id, Job.is_walkin.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Walk-in drive not found")
    job_row, company = row
    job_row.is_active = True
    job_row.review_status = "approved"
    if job_row.source_type == "community_walkin_pending":
        job_row.source_type = "community_walkin_verified"
    await db.commit()
    await db.refresh(job_row)
    return _job_to_card_out(job_row, company)


@router.patch("/walkin-drives/{job_id}/archive")
async def admin_archive_walkin_drive(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Archive an active walk-in drive."""
    job = (await db.execute(select(Job).where(Job.id == job_id, Job.is_walkin.is_(True)))).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Walk-in drive not found")
    job.is_active = False
    await db.commit()
    return {"id": str(job.id), "is_active": False}


class AdminWalkinDriveUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    experience_range: str | None = Field(default=None, max_length=64)
    experience_min_years: int | None = Field(default=None, ge=0, le=30)
    experience_max_years: int | None = Field(default=None, ge=0, le=40)
    walkin_date: date | None = None
    walkin_time_slot: str | None = Field(default=None, min_length=3, max_length=120)
    walkin_venue: str | None = Field(default=None, min_length=5, max_length=1000)
    walkin_city: str | None = Field(default=None, min_length=2, max_length=100)
    walkin_poc_details: str | None = Field(default=None, max_length=255)
    walkin_documents_required: list[str] | None = None
    walkin_category: str | None = Field(default=None, max_length=80)
    source_post_url: str | None = Field(default=None, max_length=500)


@router.patch("/walkins/{job_id}", response_model=JobCardOut)
@router.patch("/walkin-drives/{job_id}", response_model=JobCardOut)
async def admin_update_walkin_drive(
    job_id: UUID,
    payload: AdminWalkinDriveUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> JobCardOut:
    """Edit an existing walk-in interview drive."""
    row = (
        await db.execute(
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(Job.id == job_id, Job.is_walkin.is_(True))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Walk-in drive not found")
    job_row, company = row

    next_title = payload.title.strip() if payload.title else job_row.title
    next_date = payload.walkin_date if payload.walkin_date is not None else job_row.walkin_date
    next_slot = payload.walkin_time_slot.strip() if payload.walkin_time_slot else job_row.walkin_time_slot
    next_venue = payload.walkin_venue.strip() if payload.walkin_venue else job_row.walkin_venue
    next_city = payload.walkin_city.strip() if payload.walkin_city else job_row.walkin_city
    next_poc = (
        payload.walkin_poc_details.strip() or None
        if payload.walkin_poc_details is not None
        else job_row.walkin_poc_details
    )
    next_docs = (
        [d.strip() for d in payload.walkin_documents_required if d and d.strip()]
        if payload.walkin_documents_required is not None
        else job_row.walkin_documents_required
    )
    next_source = (
        payload.source_post_url.strip()[:500] or None
        if payload.source_post_url is not None
        else job_row.source_post_url
    )

    valid_drive, reasons = is_valid_walkin_drive(
        title=next_title,
        raw_text=f"{next_title}\n{job_row.description or ''}\nwalk-in drive",
        walkin_venue=next_venue,
        walkin_city=next_city,
        walkin_date=next_date,
    )
    if not valid_drive:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="; ".join(reasons))

    if payload.experience_range is not None and payload.experience_range.strip():
        next_raw_exp: str | None = payload.experience_range.strip()
    elif payload.experience_min_years is not None:
        if payload.experience_max_years is not None and payload.experience_max_years >= payload.experience_min_years:
            next_raw_exp = f"{payload.experience_min_years}-{payload.experience_max_years} yrs"
        else:
            next_raw_exp = f"{payload.experience_min_years}+ yrs"
    else:
        next_raw_exp = job_row.experience_label

    updated_job, _created = await normalize_and_upsert_job(
        db,
        RawJobPosting(
            external_job_id=job_row.external_job_id,
            company_name=company.name,
            title=next_title,
            description=job_row.description,
            locations=[f"{next_city}, India"] if next_city else list(job_row.locations or ["India"]),
            workplace_type="On-site",
            raw_experience_text=next_raw_exp,
            apply_url=job_row.apply_url,
            posted_at=job_row.posted_at.isoformat() if job_row.posted_at else None,
            is_walkin=True,
            walkin_date=next_date,
            walkin_time_slot=next_slot,
            walkin_venue=next_venue,
            walkin_city=next_city,
            walkin_documents_required=next_docs,
            walkin_poc_details=next_poc,
            walkin_category=payload.walkin_category or job_row.walkin_category,
            source_post_url=next_source,
        ),
        company=company,
        source_type="synced_portal",
        commit=True,
    )
    return _job_to_card_out(updated_job, company)


@router.delete("/walkins/{job_id}")
@router.delete("/walkin-drives/{job_id}")
async def admin_delete_walkin_drive(
    job_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Permanently delete a walk-in drive (or deactivate if referenced historically)."""
    job = (
        await db.execute(select(Job).where(Job.id == job_id, Job.is_walkin.is_(True)))
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="Walk-in drive not found")

    has_refs = (
        await db.execute(select(ReferralRequest.id).where(ReferralRequest.job_id == job.id).limit(1))
    ).scalar_one_or_none()
    if has_refs is not None:
        job.is_active = False
        job.is_walkin = False
        await db.commit()
        return {"id": str(job.id), "deleted": False, "deactivated": True}

    await db.execute(delete(Job).where(Job.id == job.id))
    await db.commit()
    return {"id": str(job_id), "deleted": True}


class RunWalkinScoutAgentRequest(BaseModel):
    city: str | None = Field(default=None, max_length=100)


@router.post("/agents/run-walkin-scout")
async def admin_run_walkin_scout_agent(
    background_tasks: BackgroundTasks,
    city: str | None = Query(default=None, description="Optional city filter or 'all_india'"),
    payload: RunWalkinScoutAgentRequest | None = None,
) -> dict[str, Any]:
    """Launch the Gemini Search Grounded Walk-in Scout Agent in BackgroundTasks."""
    target_city = (payload.city if payload and payload.city else city) or "all_india"
    cur = walkin_scout_agent.get_status()
    if cur.get("status") == "running":
        return cur
    snapshot = walkin_scout_agent.mark_queued(target_city)
    background_tasks.add_task(walkin_scout_agent.run, city=target_city)
    return snapshot


@router.get("/agents/walkin-scout-status")
async def admin_get_walkin_scout_status(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return live progress, grounded query counts, logs, and moderation totals for WalkinScoutAgent."""
    snapshot = walkin_scout_agent.get_status()
    today_date = datetime.now(IST_ZONE).date()
    approved_db = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_active.is_(True),
                    Job.is_walkin.is_(True),
                    Job.review_status == "approved",
                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
                )
            )
        ).scalar_one()
        or 0
    )
    pending_db = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_walkin.is_(True),
                    Job.review_status == "pending_review",
                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
                )
            )
        ).scalar_one()
        or 0
    )
    snapshot["approved_walkins_db"] = approved_db
    snapshot["pending_review_db"] = pending_db
    snapshot["gemini_configured"] = bool(get_settings().gemini_api_key)
    snapshot["playwright_available"] = is_playwright_available()
    if not snapshot.get("discovered_websites"):
        db_sources = (
            await db.execute(
                select(ScoutDiscoveredSource)
                .order_by(ScoutDiscoveredSource.drives_found_count.desc(), ScoutDiscoveredSource.last_crawled_at.desc().nulls_last())
                .limit(40)
            )
        ).scalars().all()
        snapshot["discovered_websites"] = [
            {
                "domain": s.domain,
                "sample_url": s.sample_url,
                "source_type": s.source_type,
                "tier_used": "tier2_playwright" if s.status == "js_rendered" else ("tier3_grounded_fallback" if s.status == "blocked" else "tier1_httpx"),
                "status": s.status,
                "drives_found": s.drives_found_count,
            }
            for s in db_sources
        ]
    return snapshot


@router.post("/sync-walkins")
async def admin_sync_walkins(
    background_tasks: BackgroundTasks,
    background: bool = Query(default=True),
) -> dict[str, Any]:
    """Run high-volume 12-city Walk-in & LinkedIn discovery (async background worker by default)."""
    if background:
        cur = walkin_scout_service.get_sync_status()
        if cur.get("status") == "running":
            return cur
        snapshot = walkin_scout_service.mark_sync_queued()
        background_tasks.add_task(walkin_scout_service.run_walkin_sync)
        return snapshot
    return await walkin_scout_service.run_walkin_sync()


@router.get("/walkin-sync-status")
async def admin_walkin_sync_status(
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return live progress, rejection diagnostics, and DB totals for walk-in crawler runs."""
    snapshot = walkin_scout_service.get_sync_status()
    today_date = datetime.now(IST_ZONE).date()
    live_active = int(
        (
            await db.execute(
                select(func.count(Job.id)).where(
                    Job.is_active.is_(True),
                    Job.is_walkin.is_(True),
                    Job.review_status == "approved",
                    or_(Job.walkin_date.is_(None), Job.walkin_date >= today_date),
                )
            )
        ).scalar_one()
        or 0
    )
    snapshot["total_active_walkins"] = live_active
    return snapshot


class ParseBulkWalkinsRequest(BaseModel):
    raw_bulk_text: str = Field(..., min_length=20, max_length=150000)


class ParseBulkWalkinsResponse(BaseModel):
    total_posts_detected: int
    valid_published: int
    new_inserted: int
    updated: int
    skipped_count: int
    rejection_reasons: list[str] = Field(default_factory=list)
    published_jobs: list[JobCardOut] = Field(default_factory=list)


@router.post("/parse-bulk-walkins", response_model=ParseBulkWalkinsResponse)
async def admin_parse_bulk_walkins(
    payload: ParseBulkWalkinsRequest,
    db: AsyncSession = Depends(get_db),
) -> ParseBulkWalkinsResponse:
    """Split 10-50 copied LinkedIn/WhatsApp walk-in posts and batch-publish valid drives."""
    import asyncio
    import hashlib

    posts = split_bulk_walkin_posts(payload.raw_bulk_text)
    if not posts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No walk-in posts detected. Separate multiple posts with blank lines or '---'.",
        )

    raw_items = [
        {"text": post_txt, "url": None, "allow_rolling_date": True}
        for post_txt in posts
    ]
    batch_size = 15
    chunks = [raw_items[i : i + batch_size] for i in range(0, len(raw_items), batch_size)]
    batch_results = await asyncio.gather(
        *(
            extract_walkins_batch_with_gemini(
                chunk,
                allow_undated_fallback=True,
                allow_office_fallback=True,
            )
            for chunk in chunks
        )
    )

    flattened: list[tuple[str, ParsedWalkinDrive, bool]] = []
    idx_post = 0
    for batch in batch_results:
        for parsed, exp_flag in batch:
            flattened.append((posts[idx_post], parsed, exp_flag))
            idx_post += 1

    new_inserted = 0
    updated = 0
    skipped = 0
    rejection_samples: list[str] = []
    published_jobs: list[JobCardOut] = []

    for post_txt, parsed, exp_flag in flattened:
        valid_drive, reasons = is_valid_walkin_drive(
            title=parsed.title,
            raw_text=post_txt,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_date=parsed.walkin_date,
        )
        if exp_flag or not valid_drive or parsed.walkin_date is None:
            skipped += 1
            if len(rejection_samples) < 8:
                preview_line = post_txt.splitlines()[0][:60] if post_txt else "Post"
                reason_str = "; ".join(reasons) if reasons else "Walk-in date already expired."
                rejection_samples.append(f"{preview_line}: {reason_str}")
            continue

        company = await ensure_company(db, parsed.company_name)
        ext_id = (
            f"walkin-{company.slug}-{parsed.walkin_date.isoformat()}-"
            f"{hashlib.sha1(parsed.title.encode('utf-8')).hexdigest()[:8]}"
        )[:128]
        apply_url = (parsed.source_url or "").strip() or company.career_portal_url

        job_row, created = await normalize_and_upsert_job(
            db,
            RawJobPosting(
                external_job_id=ext_id,
                company_name=company.name,
                title=parsed.title,
                description=post_txt[:6000],
                locations=[f"{parsed.walkin_city}, India"],
                workplace_type="On-site",
                raw_experience_text=parsed.experience_label,
                apply_url=apply_url,
                posted_at=datetime.now(timezone.utc).isoformat(),
                is_walkin=True,
                walkin_date=parsed.walkin_date,
                walkin_time_slot=parsed.walkin_time_slot,
                walkin_venue=parsed.walkin_venue,
                walkin_city=parsed.walkin_city,
                walkin_documents_required=parsed.walkin_documents_required,
                walkin_poc_details=parsed.walkin_poc_details,
                walkin_category=parsed.category,
                source_post_url=parsed.source_url,
            ),
            company=company,
            source_type="synced_portal",
            commit=False,
        )
        if created:
            new_inserted += 1
        else:
            updated += 1
        published_jobs.append(_job_to_card_out(job_row, company))

    await db.commit()
    return ParseBulkWalkinsResponse(
        total_posts_detected=len(posts),
        valid_published=len(published_jobs),
        new_inserted=new_inserted,
        updated=updated,
        skipped_count=skipped,
        rejection_reasons=rejection_samples,
        published_jobs=published_jobs,
    )


class ParseLinkedInWalkinRequest(BaseModel):
    raw_post_text: str = Field(..., min_length=15, max_length=12000)
    source_post_url: str | None = Field(default=None, max_length=500)
    auto_publish: bool = True


class ParseLinkedInWalkinResponse(BaseModel):
    parsed: ParsedWalkinDrive
    published: bool
    is_valid: bool = True
    validation_errors: list[str] = Field(default_factory=list)
    job: JobCardOut | None = None


@router.post("/parse-linkedin-walkin", response_model=ParseLinkedInWalkinResponse)
async def admin_parse_linkedin_walkin(
    payload: ParseLinkedInWalkinRequest,
    db: AsyncSession = Depends(get_db),
) -> ParseLinkedInWalkinResponse:
    """Extract a structured Walk-in Drive from any raw LinkedIn hiring post and optionally publish it."""
    parsed = await parse_walkin_post_with_ai(
        payload.raw_post_text,
        source_post_url=payload.source_post_url,
        allow_undated_fallback=False,
    )
    is_valid, reasons = is_valid_walkin_drive(
        title=parsed.title,
        raw_text=payload.raw_post_text,
        walkin_venue=parsed.walkin_venue,
        walkin_city=parsed.walkin_city,
        walkin_date=parsed.walkin_date,
        company_name=parsed.company_name,
    )

    if not payload.auto_publish:
        return ParseLinkedInWalkinResponse(
            parsed=parsed,
            published=False,
            is_valid=is_valid,
            validation_errors=reasons,
            job=None,
        )

    if not is_valid or parsed.walkin_date is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish invalid walk-in post: " + "; ".join(reasons),
        )

    company = await ensure_company(db, parsed.company_name)
    import hashlib

    ext_id = (
        f"walkin-{company.slug}-{parsed.walkin_date.isoformat()}-"
        f"{hashlib.sha1(parsed.title.encode('utf-8')).hexdigest()[:8]}"
    )[:128]
    apply_url = (parsed.source_url or "").strip() or company.career_portal_url

    job_row, _created = await normalize_and_upsert_job(
        db,
        RawJobPosting(
            external_job_id=ext_id,
            company_name=company.name,
            title=parsed.title,
            description=payload.raw_post_text.strip()[:6000],
            locations=[f"{parsed.walkin_city}, India"],
            workplace_type="On-site",
            raw_experience_text=parsed.experience_label,
            apply_url=apply_url,
            posted_at=datetime.now(timezone.utc).isoformat(),
            is_walkin=True,
            walkin_date=parsed.walkin_date,
            walkin_time_slot=parsed.walkin_time_slot,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_documents_required=parsed.walkin_documents_required,
            walkin_poc_details=parsed.walkin_poc_details,
            walkin_category=parsed.category,
            source_post_url=parsed.source_url,
        ),
        company=company,
        source_type="synced_portal",
        commit=True,
    )

    return ParseLinkedInWalkinResponse(
        parsed=parsed,
        published=True,
        job=_job_to_card_out(job_row, company),
    )


@router.post("/run-maintenance")
async def admin_run_maintenance(
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Run stale-job archiver (>45d posted / >7d unseen) and 60-day purge on demand."""
    stats = await run_job_retention_cleanup(db)
    active_remaining = int(
        (
            await db.execute(select(func.count(Job.id)).where(Job.is_active.is_(True)))
        ).scalar_one()
        or 0
    )
    return {**stats, "active_remaining": active_remaining}


@router.get("/ingestion-stats")
async def admin_ingestion_stats(
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Return per-company fetch/dedupe/archive telemetry and PostgreSQL counts."""
    preview = orchestrator.get_preview()
    scoped = load_companies_registry(scope=settings.ingestion_scope)

    active_rows = (
        await db.execute(
            select(Company.name, func.count(Job.id))
            .join(Job, Job.company_id == Company.id)
            .where(Job.is_active.is_(True))
            .group_by(Company.name)
        )
    ).all()
    archived_rows = (
        await db.execute(
            select(Company.name, func.count(Job.id))
            .join(Job, Job.company_id == Company.id)
            .where(Job.is_active.is_(False))
            .group_by(Company.name)
        )
    ).all()

    active_by_comp = {name: int(cnt) for name, cnt in active_rows}
    archived_by_comp = {name: int(cnt) for name, cnt in archived_rows}
    telem_by_comp = {t.company: t for t in preview.telemetry}

    return {
        "ingestion_scope": settings.ingestion_scope,
        "last_run_at": preview.last_run_at,
        "sync_summary": preview.sync_summary.model_dump() if preview.sync_summary else None,
        "total_companies_in_scope": len(scoped),
        "total_db_active_jobs": sum(active_by_comp.values()),
        "total_db_archived_jobs": sum(archived_by_comp.values()),
        "companies": [
            {
                "slug": cfg.slug,
                "name": cfg.name,
                "tier": cfg.tier,
                "ats_type": cfg.ats_type,
                "status": telem_by_comp[cfg.name].status if cfg.name in telem_by_comp else "partial",
                "fetched": telem_by_comp[cfg.name].fetched if cfg.name in telem_by_comp else 0,
                "india_matched": telem_by_comp[cfg.name].india_matched if cfg.name in telem_by_comp else 0,
                "new_inserted": telem_by_comp[cfg.name].new_inserted if cfg.name in telem_by_comp else 0,
                "updated": telem_by_comp[cfg.name].updated if cfg.name in telem_by_comp else 0,
                "skipped_unchanged": telem_by_comp[cfg.name].skipped_unchanged if cfg.name in telem_by_comp else 0,
                "archived": telem_by_comp[cfg.name].archived if cfg.name in telem_by_comp else 0,
                "db_active_count": active_by_comp.get(cfg.name, 0),
                "db_archived_count": archived_by_comp.get(cfg.name, 0),
                "latency_ms": telem_by_comp[cfg.name].latency_ms if cfg.name in telem_by_comp else 0,
                "error_message": telem_by_comp[cfg.name].error_message if cfg.name in telem_by_comp else None,
            }
            for cfg in scoped
        ],
    }


@router.get("/referrers", response_model=list[AdminReferrerItem])
async def list_admin_referrers(
    status_filter: str = Query(default="all", alias="status"),
    db: AsyncSession = Depends(get_db),
) -> list[AdminReferrerItem]:
    """List corporate email verification requests for admin approval/rejection."""
    stmt = (
        select(ReferrerVerification)
        .options(
            selectinload(ReferrerVerification.user),
            selectinload(ReferrerVerification.company),
        )
        .order_by(ReferrerVerification.verified_at.desc().nulls_first())
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(ReferrerVerification.verification_status == status_filter)

    rows = (await db.execute(stmt)).scalars().all()
    return [
        AdminReferrerItem(
            id=r.id,
            user_id=r.user_id,
            full_name=r.user.full_name,
            account_email=r.user.email,
            company_name=r.company.name,
            company_slug=r.company.slug,
            work_email=r.work_email,
            work_email_verified=r.work_email_verified,
            department_or_title=r.department_or_title,
            employee_tenure_years=r.employee_tenure_years,
            verification_status=r.verification_status,
            upi_id=r.upi_id,
            verified_at=r.verified_at,
        )
        for r in rows
    ]


@router.post("/referrers/{verification_id}/approve")
async def approve_admin_referrer(
    verification_id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    verif = (
        await db.execute(
            select(ReferrerVerification)
            .options(selectinload(ReferrerVerification.company))
            .where(ReferrerVerification.id == verification_id)
        )
    ).scalar_one_or_none()
    if verif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification record not found")
    if not verif.work_email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Work email OTP must be verified before admin approval",
        )
    verif.verification_status = "approved"
    verif.verified_at = datetime.now(timezone.utc)
    notified_cnt = await notify_company_waitlist(db, verif.company)
    await db.commit()
    suffix = f" ({notified_cnt} waitlisted candidates notified)" if notified_cnt > 0 else ""
    return {"message": f"Approved {verif.work_email} for {verif.company.name}.{suffix}"}


class AdminCompanyDemandItem(BaseModel):
    company_id: UUID
    company_name: str
    company_slug: str
    logo_url: str | None = None
    active_jobs_count: int = 0
    demand_count: int = 0


@router.get("/company-demand", response_model=list[AdminCompanyDemandItem])
async def get_admin_company_demand_leaderboard(
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> list[AdminCompanyDemandItem]:
    """Return top requested companies currently at 0 verified referrers, ordered by demand."""
    approved_subq = (
        select(ReferrerVerification.company_id)
        .where(ReferrerVerification.verification_status == "approved")
        .distinct()
    )
    rows = (
        await db.execute(
            select(
                Company.id,
                Company.name,
                Company.slug,
                Company.logo_url,
                Company.active_jobs_count,
                func.count(CompanyWaitlist.id).label("demand_count"),
            )
            .join(CompanyWaitlist, CompanyWaitlist.company_id == Company.id)
            .where(Company.id.not_in(approved_subq))
            .group_by(Company.id)
            .order_by(func.count(CompanyWaitlist.id).desc(), Company.active_jobs_count.desc())
            .limit(limit)
        )
    ).all()
    return [
        AdminCompanyDemandItem(
            company_id=cid,
            company_name=name,
            company_slug=slug,
            logo_url=logo_url,
            active_jobs_count=int(active_cnt or 0),
            demand_count=int(demand_cnt or 0),
        )
        for cid, name, slug, logo_url, active_cnt, demand_cnt in rows
    ]


@router.post("/referrers/{verification_id}/reject")
async def reject_admin_referrer(
    verification_id: UUID,
    _payload: AdminReferrerRejectRequest | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    verif = (
        await db.execute(
            select(ReferrerVerification).where(ReferrerVerification.id == verification_id)
        )
    ).scalar_one_or_none()
    if verif is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Verification record not found")
    verif.verification_status = "rejected"
    verif.verified_at = None
    await db.commit()
    return {"message": f"Rejected referrer verification for {verif.work_email}."}


# ---------------------------------------------------------------------------
# Fast, paginated /admin/ingest endpoints (single aggregated query, no N+1)
# ---------------------------------------------------------------------------


@router.get("/ingest/companies")
async def list_ingest_companies(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None),
    ats_type: str | None = Query(default=None),
    status_filter: Literal["all", "verified", "partial", "waf", "manual", "failed"] = Query(
        default="all", alias="status"
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return slim, paginated company ingestion status with a single aggregated query."""
    from sqlalchemy import case, text

    where_clauses: list[str] = ["c.is_active = true"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if search and search.strip():
        params["q"] = f"%{search.strip().lower()}%"
        where_clauses.append(
            "(lower(c.name) LIKE :q OR lower(COALESCE(c.ats_slug, '')) LIKE :q OR lower(c.slug) LIKE :q)"
        )
    if ats_type and ats_type.strip():
        params["ats_type"] = ats_type.strip().lower()
        where_clauses.append("lower(COALESCE(c.ats_type, '')) = :ats_type")

    waf_expr = (
        "(lower(COALESCE(c.ats_type, '')) IN ('playwright_workday', 'scout_indexed') "
        "OR lower(COALESCE(c.last_sync_message, '')) LIKE '%429%' "
        "OR lower(COALESCE(c.last_sync_message, '')) LIKE '%403%' "
        "OR lower(COALESCE(c.last_sync_message, '')) LIKE '%cloudflare%' "
        "OR lower(COALESCE(c.last_sync_message, '')) LIKE '%blocked by portal%')"
    )
    manual_expr = "(lower(COALESCE(c.ats_type, '')) = 'manual')"

    if status_filter == "verified":
        where_clauses.append("COALESCE(jc.active_jobs_count, 0) > 0")
    elif status_filter == "partial":
        where_clauses.append(
            f"(COALESCE(jc.active_jobs_count, 0) = 0 AND NOT {waf_expr} AND NOT {manual_expr})"
        )
    elif status_filter == "waf":
        where_clauses.append(waf_expr)
    elif status_filter == "manual":
        where_clauses.append(manual_expr)
    elif status_filter == "failed":
        where_clauses.append("LOWER(COALESCE(c.last_sync_status, '')) = 'error'")

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    cte_sql = """
        WITH jc AS (
            SELECT company_id, COUNT(*)::int AS active_jobs_count
            FROM jobs
            WHERE is_active = true
            GROUP BY company_id
        )
    """

    # 1. Summary aggregate query (all companies, single pass)
    summary_sql = f"""
        {cte_sql}
        SELECT
            COUNT(*)::int AS total_companies,
            COUNT(*) FILTER (WHERE COALESCE(jc.active_jobs_count, 0) > 0)::int AS verified_count,
            COUNT(*) FILTER (WHERE COALESCE(jc.active_jobs_count, 0) = 0 AND NOT {waf_expr} AND NOT {manual_expr})::int AS partial_count,
            COUNT(*) FILTER (WHERE {waf_expr})::int AS waf_count,
            COUNT(*) FILTER (WHERE {manual_expr})::int AS manual_count,
            COUNT(*) FILTER (WHERE LOWER(COALESCE(c.last_sync_status, '')) = 'error')::int AS failed_count,
            COALESCE(SUM(COALESCE(jc.active_jobs_count, 0)), 0)::int AS total_active_jobs
        FROM companies c
        LEFT JOIN jc ON jc.company_id = c.id
        WHERE c.is_active = true
    """
    summary_row = (await db.execute(text(summary_sql))).mappings().one()

    # 2. Filtered total count
    count_sql = f"""
        {cte_sql}
        SELECT COUNT(*)::int AS total
        FROM companies c
        LEFT JOIN jc ON jc.company_id = c.id
        {where_sql}
    """
    filtered_total = int((await db.execute(text(count_sql), params)).scalar() or 0)

    # 3. Single paginated list query (no N+1, slim columns only)
    items_sql = f"""
        {cte_sql}
        SELECT
            c.id,
            c.name,
            c.slug,
            c.ats_type,
            c.ats_slug,
            c.career_portal_url,
            COALESCE(jc.active_jobs_count, 0)::int AS active_jobs_count,
            c.last_sync_status,
            c.last_sync_message,
            c.last_synced_at
        FROM companies c
        LEFT JOIN jc ON jc.company_id = c.id
        {where_sql}
        ORDER BY COALESCE(jc.active_jobs_count, 0) DESC, lower(c.name) ASC
        LIMIT :limit OFFSET :offset
    """
    rows = (await db.execute(text(items_sql), params)).mappings().all()

    # Optional in-memory latency lookup (zero disk/network I/O)
    latency_by_name: dict[str, int] = {}
    cached_telemetry = getattr(orchestrator._cached_payload, "telemetry", None) or []
    for t in cached_telemetry:
        latency_by_name[t.company] = int(t.latency_ms or 0)

    items = [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "slug": r["slug"],
            "ats_type": r["ats_type"],
            "ats_slug": r["ats_slug"],
            "career_portal_url": r["career_portal_url"],
            "active_jobs_count": int(r["active_jobs_count"] or 0),
            "last_sync_status": r["last_sync_status"],
            "last_sync_message": r["last_sync_message"],
            "last_synced_at": r["last_synced_at"].isoformat() if r["last_synced_at"] else None,
            "last_duration_ms": latency_by_name.get(r["name"], 0),
        }
        for r in rows
    ]

    return {
        "items": items,
        "total": filtered_total,
        "limit": limit,
        "offset": offset,
        "summary": {
            "total_companies": int(summary_row["total_companies"] or 0),
            "verified_count": int(summary_row["verified_count"] or 0),
            "partial_count": int(summary_row["partial_count"] or 0),
            "waf_count": int(summary_row["waf_count"] or 0),
            "manual_count": int(summary_row["manual_count"] or 0),
            "failed_count": int(summary_row["failed_count"] or 0),
            "total_active_jobs": int(summary_row["total_active_jobs"] or 0),
        },
    }


@router.post("/ingest/companies/{company_slug}/sync", status_code=status.HTTP_202_ACCEPTED)
async def queue_single_company_sync(
    company_slug: str,
    background_tasks: BackgroundTasks,
    limit_per_company: int = Query(default=250, ge=0, le=500),
) -> dict[str, Any]:
    """Queue a single-company sync in the background and return 202 Accepted immediately."""
    slug_clean = company_slug.strip().lower()
    background_tasks.add_task(
        orchestrator.run_ingestion,
        limit_per_company=limit_per_company,
        company_slug=slug_clean,
    )
    return {
        "accepted": True,
        "company_slug": slug_clean,
        "status": "queued",
    }


@router.post("/ingest/bulk-sync", status_code=status.HTTP_202_ACCEPTED)
async def trigger_bulk_ats_sync(
    background_tasks: BackgroundTasks,
    limit: int | None = Query(default=None, ge=1, le=5000),
    limit_per_company: int = Query(default=250, ge=0, le=500),
    only_failed: bool = Query(default=False),
    status_filter: Literal["all", "verified", "partial", "waf", "manual", "failed"] = Query(
        default="all", alias="status"
    ),
    ats_type: str | None = Query(default=None),
) -> dict[str, Any]:
    """Trigger non-blocking parallel chunked bulk ATS sync and return 202 Accepted."""
    from app.services.ats_sync_service import get_bulk_sync_progress, run_bulk_ats_sync

    current = get_bulk_sync_progress()
    if current.get("status") == "running":
        return {"accepted": False, "already_running": True, **current}

    effective_filter = "failed" if only_failed else status_filter
    only_ats = (ats_type.strip().lower(),) if (ats_type and ats_type.strip()) else None

    background_tasks.add_task(
        run_bulk_ats_sync,
        limit=limit,
        limit_per_company=limit_per_company,
        only_ats_types=only_ats,
        only_failed=only_failed,
        status_filter=effective_filter,
    )
    return {
        "accepted": True,
        "status": "queued",
        "section": effective_filter,
        "limit": limit,
        "only_failed": only_failed,
    }


@router.get("/ingest/bulk-sync/status")
async def get_bulk_ats_sync_status() -> dict[str, Any]:
    """Return live progress for the running/most recent bulk ATS sync."""
    from app.services.ats_sync_service import get_bulk_sync_progress

    return get_bulk_sync_progress()


@router.get("/ingest/sync-status")
async def get_ingest_sync_status() -> dict[str, Any]:
    """Return live bulk sync progress (polled by /admin/ingest banner)."""
    from app.services.ats_sync_service import get_bulk_sync_progress

    return get_bulk_sync_progress()


@router.post("/ingest/sync-cancel")
async def cancel_ingest_sync() -> dict[str, Any]:
    """Request clean cancellation of the running bulk ATS sync after its current chunk."""
    from app.services.ats_sync_service import request_bulk_sync_cancel

    return request_bulk_sync_cancel()
