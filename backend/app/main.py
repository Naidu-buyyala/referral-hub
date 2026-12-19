import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Query, Request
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


@app.post("/api/v1/ingest/run", response_model=IngestResultPayload)
async def run_ingestion(
    limit_per_company: int = Query(default=250, ge=0, le=500),
    mark_missing_inactive: bool | None = Query(default=None),
    company_slug: str | None = Query(default=None),
    _admin: User = Depends(require_admin),
) -> IngestResultPayload:
    """Trigger a live fetch across all scoped portals (or one `company_slug`) and upsert into PostgreSQL.

    Pass `limit_per_company=0` to fetch all active India openings from every portal.
    """
    return await orchestrator.run_ingestion(
        limit_per_company=limit_per_company,
        mark_missing_inactive=mark_missing_inactive,
        company_slug=company_slug,
    )


@app.get("/api/v1/ingest/preview", response_model=IngestResultPayload)
async def preview_ingestion(
    _admin: User = Depends(require_admin),
) -> IngestResultPayload:
    """Return latest cached normalized India jobs and per-company telemetry."""
    return orchestrator.get_preview()
