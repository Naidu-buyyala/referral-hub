import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import router as auth_router
from app.api.deps import require_admin
from app.api.jobs import (
    companies_router,
    public_router,
    router as jobs_router,
    walkins_router,
)
from app.api.payouts import router as payouts_router
from app.api.pro import router as pro_router
from app.api.profile import router as profile_router
from app.api.proofs import router as proofs_router
from app.api.referrals import router as referrals_router
from app.api.referrer import router as referrer_router
from app.api.users import notifications_router, router as users_router
from app.api.v1.endpoints.admin import router as admin_router
from app.api.v1.endpoints.insights import router as insights_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.db.models import User
from app.db.repository import sync_registry_to_db
from app.db.session import AsyncSessionLocal
from app.fetchers.orchestrator import orchestrator, verify_fetcher_compliance
from app.schemas.job import IngestResultPayload
from app.services.maintenance_service import nightly_retention_background_loop
from app.services.sla_service import sla_refund_background_loop

logger = logging.getLogger(__name__)
settings = get_settings()
UPLOADS_DIR = Path(__file__).resolve().parents[1] / "uploads"
(UPLOADS_DIR / "proofs").mkdir(parents=True, exist_ok=True)
(UPLOADS_DIR / "resumes").mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Verify fetcher compliance, seed registry companies, and run 24-hour SLA loop."""
    verify_fetcher_compliance()
    try:
        async with AsyncSessionLocal() as session:
            await sync_registry_to_db(session)
    except Exception as exc:
        logger.warning("Startup company seed skipped (DB may not be ready yet): %s", exc)

    stop_event = asyncio.Event()
    worker_task = asyncio.create_task(sla_refund_background_loop(stop_event, interval_seconds=30))
    retention_task = asyncio.create_task(
        nightly_retention_background_loop(stop_event, interval_seconds=86400)
    )
    try:
        yield
    finally:
        stop_event.set()
        for task in (worker_task, retention_task):
            try:
                await asyncio.wait_for(task, timeout=5.0)
            except asyncio.TimeoutError:
                task.cancel()


app = FastAPI(
    title="ReferHub API",
    version="1.0.0",
    description="Verified employee job referral marketplace API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(SQLAlchemyError)
async def sqlalchemy_exception_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    """Return a structured 503 response when PostgreSQL queries fail."""
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "PostgreSQL query failed (ensure Postgres 16 is running on port 5432 "
                f"and `alembic upgrade head` has been executed). Details: {type(exc).__name__}"
            )
        },
    )


@app.exception_handler(OSError)
async def os_exception_handler(_request: Request, exc: OSError) -> JSONResponse:
    """Return a structured 503 response when PostgreSQL TCP socket is unreachable."""
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                "Cannot connect to PostgreSQL on 127.0.0.1:5432. "
                "Start Docker Desktop (`docker compose up -d --wait`) or local PostgreSQL, "
                f"then run `alembic upgrade head`. ({exc})"
            )
        },
    )


app.mount("/uploads", StaticFiles(directory=str(UPLOADS_DIR)), name="uploads")

app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(pro_router)
app.include_router(referrer_router)
app.include_router(referrals_router)
app.include_router(proofs_router)
app.include_router(payouts_router)
app.include_router(jobs_router)
app.include_router(walkins_router)
app.include_router(companies_router)
app.include_router(public_router)
app.include_router(admin_router)
app.include_router(insights_router)
app.include_router(users_router)
app.include_router(notifications_router)
app.include_router(webhooks_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok", "service": f"{settings.app_name} API"}


@app.post("/api/v1/ingest/run", status_code=202)
async def run_ingestion(
    background_tasks: BackgroundTasks,
    limit_per_company: int = Query(default=250, ge=0, le=500),
    mark_missing_inactive: bool | None = Query(default=None),
    company_slug: str | None = Query(default=None),
    _admin: User = Depends(require_admin),
):
    """Trigger a non-blocking bulk ATS sync (202 Accepted) or a single-company sync."""
    from app.services.ats_sync_service import get_bulk_sync_progress, run_bulk_ats_sync

    if not company_slug:
        current = get_bulk_sync_progress()
        if current.get("status") == "running":
            return {"accepted": False, "already_running": True, **current}
        background_tasks.add_task(
            run_bulk_ats_sync,
            limit_per_company=limit_per_company,
        )
        return {
            "accepted": True,
            "status": "running",
            "total": current.get("total", 0),
        }

    return await orchestrator.run_ingestion(
        limit_per_company=limit_per_company,
        mark_missing_inactive=mark_missing_inactive,
        company_slug=company_slug,
    )


@app.get("/api/v1/ingest/preview")
async def preview_ingestion(
    limit: int = Query(default=50, ge=0, le=200),
    offset: int = Query(default=0, ge=0),
    include_telemetry: bool = Query(default=False),
    _admin: User = Depends(require_admin),
):
    """Return a slim, paginated preview (never dumps 70+ MB of full job descriptions)."""
    payload = orchestrator.get_preview()
    sliced_jobs = payload.jobs[offset : offset + limit] if limit > 0 else []
    slim_jobs = [
        {
            "external_job_id": j.external_job_id,
            "company_name": j.company_name,
            "title": j.title,
            "normalized_role": j.normalized_role,
            "locations": j.locations,
            "workplace_type": j.workplace_type,
            "experience_label": j.experience_label,
            "apply_url": j.apply_url,
            "posted_at": j.posted_at,
        }
        for j in sliced_jobs
    ]
    return {
        "last_run_at": payload.last_run_at,
        "total_jobs": payload.total_jobs,
        "limit": limit,
        "offset": offset,
        "sync_summary": payload.sync_summary.model_dump() if payload.sync_summary else None,
        "telemetry": (
            [t.model_dump() for t in payload.telemetry[offset : offset + limit]]
            if include_telemetry
            else []
        ),
        "jobs": slim_jobs,
    }


@app.post("/api/v1/ingest/waf-sync")
async def trigger_waf_sync(
    company_slug: str | None = Query(default=None),
    mode: str = Query(default="all", description="all | playwright_workday | scout_indexed"),
    limit_per_company: int = Query(default=200, ge=0, le=500),
    _admin: User = Depends(require_admin),
):
    """On-demand WAF fallback sync for `playwright_workday` and/or `scout_indexed` companies."""
    from app.config.companies_registry import load_companies_registry
    from app.services.playwright_workday_sync import sync_playwright_workday_companies
    from app.services.scout_indexed_sync import sync_scout_indexed_companies

    telemetry_out = []
    summaries = []
    slug_clean = company_slug.strip().lower() if company_slug else None

    if slug_clean:
        cfgs = {c.slug: c for c in load_companies_registry(scope="all_india")}
        cfg = cfgs.get(slug_clean)
        if not cfg:
            raise HTTPException(status_code=404, detail=f"Unknown company slug '{slug_clean}'.")
        if cfg.ats_type == "scout_indexed":
            t, s = await sync_scout_indexed_companies(company_slug=slug_clean)
        else:
            t, s = await sync_playwright_workday_companies(
                company_slug=slug_clean, limit_per_company=limit_per_company
            )
        telemetry_out.extend(t)
        if s:
            summaries.append(s)
    else:
        if mode in ("all", "playwright_workday"):
            t, s = await sync_playwright_workday_companies(limit_per_company=limit_per_company)
            telemetry_out.extend(t)
            if s:
                summaries.append(s)
        if mode in ("all", "scout_indexed"):
            t, s = await sync_scout_indexed_companies()
            telemetry_out.extend(t)
            if s:
                summaries.append(s)

    return {
        "ok": True,
        "telemetry": [t.model_dump() for t in telemetry_out],
        "jobs_synced": sum(t.india_matched for t in telemetry_out),
        "summary": summaries[-1].model_dump() if summaries else None,
    }
