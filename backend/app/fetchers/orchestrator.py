import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException, status

from app.config.companies_registry import (
    COMPANIES_BY_SLUG,
    COMPANIES_REGISTRY,
    CompanyConfig,
    load_companies_registry,
    reload_companies_registry,
)
from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.fetchers.adapters.smartrecruiters import SmartRecruitersAdapter
from app.fetchers.adapters.workday import WorkdayAdapter
from app.fetchers.ai_job_scout import AIJobScout
from app.fetchers.ats import (
    AshbyATSAdapter,
    AtlassianATSAdapter,
    BambooHRATSAdapter,
    GemATSAdapter,
    GreenhouseATSAdapter,
    KekaATSAdapter,
    LeverATSAdapter,
    ManatalATSAdapter,
    PersonioATSAdapter,
    PinpointATSAdapter,
    RecruiteeATSAdapter,
    RecruiterboxATSAdapter,
    RipplingATSAdapter,
    SmartRecruitersATSAdapter,
    SuccessFactorsATSAdapter,
    TeamtailorATSAdapter,
    UrbanCompanyATSAdapter,
    WorkableATSAdapter,
    ZohoRecruitATSAdapter,
    ZwayamATSAdapter,
)
from app.fetchers.base import BaseJobFetcher
from app.fetchers.india_bulk_aggregator import IndiaBulkAggregator
from app.fetchers.india_public_feeds import IndiaPublicFeedsAggregator
from app.schemas.job import CompanyTelemetry, IngestResultPayload, NormalizedJob, SyncSummary
from app.services.job_ingestion_service import (
    normalize_and_upsert_batch,
    normalize_raw_job,
    sync_registry_to_db,
)
from app.services.maintenance_service import run_job_retention_cleanup

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CACHE_FILE = DATA_DIR / "phase1_verified_jobs.json"
MAX_CONCURRENT_FETCHES = 25
MAX_RATE_LIMITED_ATS_CONCURRENT = 2


class SingleCompanyWAFFetcher(BaseJobFetcher):
    """On-demand wrapper so single-company Sync invokes Playwright/Scout-Indexed directly."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[Any], int | None]:
        ats_type = (self.config.ats_type or "").strip().lower()
        if ats_type == "scout_indexed":
            from app.services.scout_indexed_sync import fetch_scout_indexed_company

            jobs, tel = await fetch_scout_indexed_company(self.config)
            self._last_portal_fetched_count = tel.fetched
            if tel.status == "error" and tel.error_message:
                raise RuntimeError(tel.error_message)
            return jobs, tel.total_available

        from playwright.async_api import async_playwright
        from app.services.playwright_workday_sync import fetch_workday_company_via_playwright

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
            )
            try:
                jobs, tel = await fetch_workday_company_via_playwright(
                    browser, self.config, limit=limit
                )
            finally:
                await browser.close()

        self._last_portal_fetched_count = tel.fetched
        if tel.status == "error" and tel.error_message:
            raise RuntimeError(tel.error_message)
        return jobs, tel.total_available


class DeferredWAFFetcher(BaseJobFetcher):
    """No-op placeholder so fast bulk httpx runs skip Playwright/Scout-Indexed companies cleanly."""

    def __init__(self, config: CompanyConfig, reason: str) -> None:
        self.config = config
        self.company_name = config.name
        self._reason = reason

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[Any], int | None]:
        self._last_portal_fetched_count = 0
        self._last_status_override = "partial"
        self._last_message_override = self._reason
        return [], 0


def build_fetcher(cfg: CompanyConfig) -> BaseJobFetcher:
    """Instantiate the universal public ATS adapter or Hybrid AI Scout for a company."""
    ats_type = (cfg.ats_type or cfg.ats_provider).strip().lower()
    if ats_type == "playwright_workday":
        return DeferredWAFFetcher(cfg, "Queued for daily Playwright Workday worker")
    if ats_type == "scout_indexed":
        return DeferredWAFFetcher(cfg, "Managed via Scout Search Index")
    if ats_type == "greenhouse":
        return GreenhouseATSAdapter(cfg)
    if ats_type == "lever":
        return LeverATSAdapter(cfg)
    if ats_type == "ashby":
        return AshbyATSAdapter(cfg)
    if ats_type == "smartrecruiters":
        return SmartRecruitersATSAdapter(cfg)
    if ats_type == "workable":
        return WorkableATSAdapter(cfg)
    if ats_type == "zwayam":
        return ZwayamATSAdapter(cfg)
    if ats_type == "zohorecruit":
        return ZohoRecruitATSAdapter(cfg)
    if ats_type == "recruitee":
        return RecruiteeATSAdapter(cfg)
    if ats_type == "rippling":
        return RipplingATSAdapter(cfg)
    if ats_type == "bamboohr":
        return BambooHRATSAdapter(cfg)
    if ats_type == "successfactors":
        return SuccessFactorsATSAdapter(cfg)
    if ats_type == "manatal":
        return ManatalATSAdapter(cfg)
    if ats_type == "gem":
        return GemATSAdapter(cfg)
    if ats_type == "recruiterbox":
        return RecruiterboxATSAdapter(cfg)
    if ats_type == "pinpoint":
        return PinpointATSAdapter(cfg)
    if ats_type == "teamtailor":
        return TeamtailorATSAdapter(cfg)
    if ats_type == "personio":
        return PersonioATSAdapter(cfg)
    if ats_type == "atlassian":
        return AtlassianATSAdapter(cfg)
    if ats_type == "keka":
        return KekaATSAdapter(cfg)
    if ats_type == "urbancompany":
        return UrbanCompanyATSAdapter(cfg)
    return AIJobScout(cfg)


def verify_fetcher_compliance(scope: str | None = "all_india") -> list[str]:
    """Verify every registered company uses BaseJobFetcher and inherits central normalization."""
    verified_slugs: list[str] = []
    for cfg in load_companies_registry(scope=scope):
        fetcher = build_fetcher(cfg)
        if not isinstance(fetcher, BaseJobFetcher):
            raise RuntimeError(
                f"Company '{cfg.name}' fetcher {type(fetcher).__name__} must inherit BaseJobFetcher"
            )
        if type(fetcher).run is not BaseJobFetcher.run:
            raise RuntimeError(
                f"Company '{cfg.name}' fetcher {type(fetcher).__name__} illegally overrides run()"
            )
        if not getattr(fetcher, "USES_SHARED_NORMALIZER", False):
            raise RuntimeError(
                f"Company '{cfg.name}' fetcher must use shared experience_parser normalization"
            )
        verified_slugs.append(cfg.slug)
    return verified_slugs


class IngestionOrchestrator:
    """Coordinates scoped multi-tier job fetching, deduplication, Postgres persistence, and caching."""

    def __init__(self, cache_path: Path = CACHE_FILE) -> None:
        self.cache_path = cache_path
        verify_fetcher_compliance()
        self.fetchers_by_slug: dict[str, BaseJobFetcher] = {
            cfg.slug: build_fetcher(cfg) for cfg in COMPANIES_REGISTRY
        }
        self.fetchers: list[BaseJobFetcher] = list(self.fetchers_by_slug.values())
        self._cached_payload: IngestResultPayload = self._load_from_disk()
        self._lock = asyncio.Lock()
        self._bulk_aggregator = IndiaBulkAggregator()
        self._public_feeds_aggregator = IndiaPublicFeedsAggregator()
        self._sync_started_mono: float | None = None
        self._sync_status: dict[str, Any] = {
            "status": "idle",
            "companies_processed": 0,
            "total_companies": len(self.fetchers),
            "jobs_fetched": self._cached_payload.total_jobs,
            "jobs_upserted": (
                (self._cached_payload.sync_summary.inserted + self._cached_payload.sync_summary.updated)
                if self._cached_payload.sync_summary
                else 0
            ),
            "elapsed_seconds": 0.0,
            "last_error": None,
            "sync_summary": (
                self._cached_payload.sync_summary.model_dump()
                if self._cached_payload.sync_summary
                else None
            ),
        }

    def get_sync_status(self) -> dict[str, Any]:
        snapshot = dict(self._sync_status)
        if snapshot["status"] == "running" and self._sync_started_mono is not None:
            snapshot["elapsed_seconds"] = round(time.perf_counter() - self._sync_started_mono, 1)
        return snapshot

    def mark_sync_queued(self, total_companies: int) -> dict[str, Any]:
        self._sync_started_mono = time.perf_counter()
        self._sync_status = {
            "status": "running",
            "companies_processed": 0,
            "total_companies": total_companies,
            "jobs_fetched": 0,
            "jobs_upserted": 0,
            "elapsed_seconds": 0.0,
            "last_error": None,
            "sync_summary": None,
        }
        return self.get_sync_status()

    def refresh_registry(self) -> list[CompanyConfig]:
        """Reload companies_registry.json from disk and rebuild fetcher instances."""
        all_configs = reload_companies_registry(scope="all_india")
        verify_fetcher_compliance(scope="all_india")
        self.fetchers_by_slug = {
            cfg.slug: build_fetcher(cfg) for cfg in all_configs
        }
        self.fetchers = list(self.fetchers_by_slug.values())
        self._cached_payload.telemetry = self._ensure_all_companies_in_telemetry(
            self._cached_payload.telemetry,
            all_configs,
        )
        return all_configs

    def _default_telemetry_entry(self, company_name: str) -> CompanyTelemetry:
        return CompanyTelemetry(
            company=company_name,
            status="partial",
            jobs_fetched=0,
            fetched=0,
            india_matched=0,
            new_inserted=0,
            updated=0,
            skipped_unchanged=0,
            archived=0,
            latency_ms=0,
            error_message="Not fetched yet — click 'Sync' to fetch active India openings.",
        )

    def _ensure_all_companies_in_telemetry(
        self,
        telemetry: list[CompanyTelemetry],
        configs: list[CompanyConfig] | None = None,
    ) -> list[CompanyTelemetry]:
        target_configs = configs or COMPANIES_REGISTRY
        by_name = {t.company: t for t in telemetry}
        return [
            by_name.get(cfg.name) or self._default_telemetry_entry(cfg.name)
            for cfg in target_configs
        ]

    def _load_from_disk(self) -> IngestResultPayload:
        if self.cache_path.exists():
            try:
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                parsed = IngestResultPayload.model_validate(raw)
                parsed.telemetry = self._ensure_all_companies_in_telemetry(parsed.telemetry)
                return parsed
            except Exception:
                pass
        return IngestResultPayload(
            last_run_at=None,
            total_jobs=0,
            telemetry=[self._default_telemetry_entry(cfg.name) for cfg in COMPANIES_REGISTRY],
            sync_summary=None,
            jobs=[],
        )

    def get_preview(self) -> IngestResultPayload:
        """Return latest cached ingestion results and per-company telemetry."""
        self._cached_payload.telemetry = self._ensure_all_companies_in_telemetry(
            self._cached_payload.telemetry
        )
        return self._cached_payload

    async def _run_throttled(
        self,
        semaphore: asyncio.Semaphore,
        ats_semaphore: asyncio.Semaphore,
        fetcher: BaseJobFetcher,
        client: httpx.AsyncClient,
        limit: int,
    ) -> tuple[list[NormalizedJob], CompanyTelemetry]:
        async with semaphore:
            is_rate_limited_adapter = isinstance(
                fetcher,
                (
                    WorkdayAdapter,
                    SmartRecruitersAdapter,
                    SmartRecruitersATSAdapter,
                    ZwayamATSAdapter,
                    ZohoRecruitATSAdapter,
                    WorkableATSAdapter,
                    PersonioATSAdapter,
                ),
            ) or (
                isinstance(fetcher, AIJobScout)
                and isinstance(fetcher._stage_a, (WorkdayAdapter, SmartRecruitersAdapter))
            )
            if is_rate_limited_adapter:
                async with ats_semaphore:
                    return await fetcher.run(client, limit=limit)
            return await fetcher.run(client, limit=limit)

    async def run_ingestion(
        self,
        limit_per_company: int = 250,
        mark_missing_inactive: bool | None = None,
        company_slug: str | None = None,
        scope: str | None = None,
    ) -> IngestResultPayload:
        """Run active fetchers for `INGESTION_SCOPE` (or one `company_slug`), normalize, and upsert."""
        all_configs = reload_companies_registry(scope="all_india")
        active_scope = (scope or get_settings().ingestion_scope or "all_india").strip().lower()
        scoped_configs = load_companies_registry(scope=active_scope)
        self.fetchers_by_slug = {cfg.slug: build_fetcher(cfg) for cfg in all_configs}
        self.fetchers = list(self.fetchers_by_slug.values())
        target_fetchers: list[BaseJobFetcher]
        single_company_name: str | None = None

        if company_slug:
            slug_clean = company_slug.strip().lower()
            cfg = next((c for c in all_configs if c.slug == slug_clean), None)
            if not cfg:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Unknown company slug '{company_slug}'.",
                )
            if (cfg.ats_type or "").strip().lower() in ("playwright_workday", "scout_indexed"):
                fetcher = SingleCompanyWAFFetcher(cfg)
            else:
                fetcher = build_fetcher(cfg)
            self.fetchers_by_slug[slug_clean] = fetcher
            target_fetchers = [fetcher]
            single_company_name = cfg.name
        else:
            target_fetchers = [build_fetcher(cfg) for cfg in scoped_configs]

        async with self._lock:
            self._sync_started_mono = time.perf_counter()
            self._sync_status = {
                "status": "running",
                "companies_processed": 0,
                "total_companies": len(target_fetchers),
                "jobs_fetched": 0,
                "jobs_upserted": 0,
                "elapsed_seconds": 0.0,
                "last_error": None,
                "sync_summary": None,
            }

            try:
                limits = httpx.Limits(max_connections=60, max_keepalive_connections=30)
                timeout = httpx.Timeout(10.0, connect=5.0)
                semaphore = asyncio.Semaphore(MAX_CONCURRENT_FETCHES)
                ats_semaphore = asyncio.Semaphore(MAX_RATE_LIMITED_ATS_CONCURRENT)

                fetched_jobs: list[NormalizedJob] = []
                seen_keys: set[tuple[str, str]] = set()
                fresh_telemetry_map: dict[str, CompanyTelemetry] = {}

                async with httpx.AsyncClient(
                    timeout=timeout,
                    limits=limits,
                    follow_redirects=True,
                ) as client:
                    async def _run_named(f: BaseJobFetcher):
                        try:
                            res = await self._run_throttled(
                                semaphore, ats_semaphore, f, client, limit_per_company
                            )
                            return f, res
                        except Exception as exc:  # pragma: no cover
                            return f, exc

                    tasks = [asyncio.create_task(_run_named(f)) for f in target_fetchers]
                    aggregator_task = (
                        asyncio.create_task(self._bulk_aggregator.fetch_jobs(client))
                        if (single_company_name is None and self._bulk_aggregator.is_configured())
                        else None
                    )
                    public_feeds_task = (
                        asyncio.create_task(self._public_feeds_aggregator.fetch_jobs(client))
                        if single_company_name is None
                        else None
                    )

                    for fut in asyncio.as_completed(tasks):
                        fetcher, result = await fut
                        self._sync_status["companies_processed"] += 1
                        if isinstance(result, BaseException):
                            fresh_telemetry_map[fetcher.company_name] = CompanyTelemetry(
                                company=fetcher.company_name,
                                status="error",
                                jobs_fetched=0,
                                fetched=0,
                                india_matched=0,
                                total_available=None,
                                latency_ms=0,
                                error_message=f"{type(result).__name__}: {str(result)[:220]}",
                            )
                        else:
                            company_jobs, telemetry = result
                            unique_company_count = 0
                            for job in company_jobs:
                                dedupe_key = (job.company_name, job.external_job_id)
                                if dedupe_key not in seen_keys:
                                    seen_keys.add(dedupe_key)
                                    fetched_jobs.append(job)
                                    unique_company_count += 1
                            if (
                                telemetry.status == "success"
                                and unique_company_count != telemetry.jobs_fetched
                            ):
                                telemetry.jobs_fetched = unique_company_count
                                telemetry.india_matched = unique_company_count
                            fresh_telemetry_map[telemetry.company] = telemetry

                        self._sync_status["jobs_fetched"] = len(fetched_jobs)
                        self._sync_status["elapsed_seconds"] = round(
                            time.perf_counter() - self._sync_started_mono, 1
                        )

                    for agg_task, agg_label in (
                        (aggregator_task, "Aggregator"),
                        (public_feeds_task, "PublicFeeds"),
                    ):
                        if agg_task is None:
                            continue
                        try:
                            agg_raw = await agg_task
                            for raw_item in agg_raw:
                                norm_agg = normalize_raw_job(raw_item)
                                d_key = (norm_agg.company_name, norm_agg.external_job_id)
                                if d_key not in seen_keys:
                                    seen_keys.add(d_key)
                                    fetched_jobs.append(norm_agg)
                            self._sync_status["jobs_fetched"] = len(fetched_jobs)
                        except Exception as exc:
                            self._sync_status["last_error"] = f"{agg_label}: {exc}"

                should_mark_inactive = (
                    (limit_per_company == 0)
                    if mark_missing_inactive is None
                    else mark_missing_inactive
                )

                if single_company_name is not None:
                    prev_telemetry = {t.company: t for t in self._cached_payload.telemetry}
                    prev_telemetry.update(fresh_telemetry_map)
                    telemetry_list = self._ensure_all_companies_in_telemetry(
                        list(prev_telemetry.values())
                    )
                    kept_jobs = [
                        j
                        for j in self._cached_payload.jobs
                        if j.company_name != single_company_name
                    ]
                    combined_jobs = [*fetched_jobs, *kept_jobs]
                    upsert_telemetry = list(fresh_telemetry_map.values())
                else:
                    prev_telemetry = {t.company: t for t in self._cached_payload.telemetry}
                    prev_telemetry.update(fresh_telemetry_map)
                    telemetry_list = self._ensure_all_companies_in_telemetry(
                        list(prev_telemetry.values()),
                        scoped_configs if active_scope != "top_25" else COMPANIES_REGISTRY,
                    )
                    combined_jobs = fetched_jobs
                    upsert_telemetry = [
                        fresh_telemetry_map.get(cfg.name)
                        or self._default_telemetry_entry(cfg.name)
                        for cfg in scoped_configs
                    ]

                sync_summary: SyncSummary
                try:
                    async with AsyncSessionLocal() as session:
                        await sync_registry_to_db(session)
                        sync_summary = await normalize_and_upsert_batch(
                            session,
                            fetched_jobs,
                            upsert_telemetry,
                            mark_missing_inactive=should_mark_inactive,
                        )
                        if single_company_name is None:
                            cleanup_stats = await run_job_retention_cleanup(session)
                            sync_summary.marked_inactive += cleanup_stats["archived"]
                            sync_summary.purged_archived += cleanup_stats["purged"]
                except Exception as exc:
                    sync_summary = SyncSummary(
                        inserted=0,
                        updated=0,
                        skipped_unchanged=0,
                        marked_inactive=0,
                        purged_archived=0,
                        total_active=0,
                        persisted_to_db=False,
                        db_error=f"{type(exc).__name__}: {str(exc)[:240]}",
                    )

                payload = IngestResultPayload(
                    last_run_at=datetime.now(timezone.utc).isoformat(),
                    total_jobs=len(combined_jobs),
                    telemetry=telemetry_list,
                    sync_summary=sync_summary,
                    jobs=combined_jobs,
                )

                self._cached_payload = payload
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                self.cache_path.write_text(
                    payload.model_dump_json(indent=2),
                    encoding="utf-8",
                )

                self._sync_status = {
                    "status": "completed",
                    "companies_processed": len(target_fetchers),
                    "total_companies": len(target_fetchers),
                    "jobs_fetched": len(fetched_jobs),
                    "jobs_upserted": sync_summary.inserted + sync_summary.updated,
                    "elapsed_seconds": round(
                        time.perf_counter() - self._sync_started_mono, 1
                    ),
                    "last_error": sync_summary.db_error,
                    "sync_summary": sync_summary.model_dump(),
                }
                return payload
            except Exception as exc:
                self._sync_status["status"] = "failed"
                self._sync_status["last_error"] = str(exc)[:240]
                self._sync_status["elapsed_seconds"] = round(
                    time.perf_counter() - self._sync_started_mono, 1
                )
                raise


orchestrator = IngestionOrchestrator()
