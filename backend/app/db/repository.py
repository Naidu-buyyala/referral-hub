from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Company
from app.schemas.job import CompanyTelemetry, NormalizedJob, RawJobPosting, SyncSummary
from app.services.job_ingestion_service import (
    ensure_company,
    normalize_and_upsert_batch,
    seed_all_companies,
    sync_registry_to_db,
)


async def upsert_ingestion_results(
    session: AsyncSession,
    jobs: list[RawJobPosting | NormalizedJob],
    telemetry: list[CompanyTelemetry],
    *,
    mark_missing_inactive: bool = False,
) -> SyncSummary:
    """Delegate ingestion batch persistence to the single central normalization gate."""
    return await normalize_and_upsert_batch(
        session,
        jobs,
        telemetry,
        mark_missing_inactive=mark_missing_inactive,
    )


__all__ = [
    "Company",
    "ensure_company",
    "seed_all_companies",
    "sync_registry_to_db",
    "upsert_ingestion_results",
]
