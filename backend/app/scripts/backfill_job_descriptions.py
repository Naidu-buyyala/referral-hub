"""Async batched backfill for missing/placeholder active job descriptions."""
from __future__ import annotations

import argparse
import asyncio
import logging

import httpx
from sqlalchemy import func, or_, select

from app.db.models import Company, Job
from app.db.session import AsyncSessionLocal, engine
from app.services.job_description_hydrator import (
    apply_hydrated_description_to_job,
    fetch_hydrated_description_text,
    is_placeholder_description,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def backfill_job_descriptions(
    *,
    company_name: str | None = None,
    limit: int = 0,
    concurrency: int = 5,
) -> dict[str, int]:
    """Hydrate missing/placeholder descriptions across active jobs using asyncio.Semaphore(5)."""
    sem = asyncio.Semaphore(max(1, concurrency))
    stats = {"scanned": 0, "hydrated": 0, "skipped_blocked": 0}

    async with AsyncSessionLocal() as db:
        stmt = (
            select(Job, Company)
            .join(Company, Job.company_id == Company.id)
            .where(
                Job.is_active.is_(True),
                Job.is_walkin.is_(False),
                or_(
                    Job.description.is_(None),
                    func.length(Job.description) < 120,
                    Job.description.ilike("%Full role summary is hosted on%"),
                    Job.description.ilike("%Click Review original%"),
                    Job.description.ilike("%hosted on the official career portal%"),
                    Job.description.ilike("%View full description on%"),
                ),
            )
            .order_by(Job.last_seen_at.desc())
        )
        if company_name and company_name.strip():
            stmt = stmt.where(func.lower(Company.name) == company_name.strip().lower())
        if limit > 0:
            stmt = stmt.limit(limit)

        rows = (await db.execute(stmt)).all()
        candidates = [(job, comp) for job, comp in rows if is_placeholder_description(job.description)]
        stats["scanned"] = len(candidates)

        if not candidates:
            await engine.dispose()
            return stats

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(12.0, connect=5.0),
            follow_redirects=True,
        ) as client:

            async def _fetch_one(job: Job, comp: Company) -> tuple[Job, str]:
                async with sem:
                    text = await fetch_hydrated_description_text(job, comp, client=client)
                    return job, text

            batch_size = 25
            for idx in range(0, len(candidates), batch_size):
                chunk = candidates[idx : idx + batch_size]
                results = await asyncio.gather(
                    *(_fetch_one(job, comp) for job, comp in chunk),
                    return_exceptions=True,
                )
                for res in results:
                    if isinstance(res, BaseException):
                        stats["skipped_blocked"] += 1
                        continue
                    job_obj, hydrated_text = res
                    if not apply_hydrated_description_to_job(job_obj, hydrated_text):
                        stats["skipped_blocked"] += 1
                        continue

                    stats["hydrated"] += 1

                await db.commit()
                logger.info(
                    "Backfill progress: %d/%d scanned, %d hydrated",
                    min(idx + batch_size, len(candidates)),
                    len(candidates),
                    stats["hydrated"],
                )

    await engine.dispose()
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill missing/placeholder job descriptions.")
    parser.add_argument("--company", default=None, help="Optional exact company name filter")
    parser.add_argument("--limit", type=int, default=0, help="Max jobs to process (0 = all)")
    parser.add_argument("--concurrency", type=int, default=5, help="Semaphore concurrency (default 5)")
    args = parser.parse_args()

    res = asyncio.run(
        backfill_job_descriptions(
            company_name=args.company,
            limit=args.limit,
            concurrency=args.concurrency,
        )
    )
    print(f"Backfill complete: {res['hydrated']} descriptions hydrated cleanly (scanned={res['scanned']}, skipped={res['skipped_blocked']}).")


if __name__ == "__main__":
    main()
