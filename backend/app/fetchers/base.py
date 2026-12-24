import time
from abc import ABC, abstractmethod
from collections.abc import Sequence

import httpx

from app.fetchers.diagnostics import classify_diagnostic_code, mark_host_rate_limited
from app.schemas.job import CompanyTelemetry, NormalizedJob, RawJobPosting


class BaseJobFetcher(ABC):
    """Base contract for every company job ingestion connector.

    Subclasses implement `fetch_jobs(...)` returning raw portal postings
    (`RawJobPosting`). Derived fields (`experience_min_years`, `experience_max_years`,
    `seniority_level`, `normalized_role`, `skills`) and 60-day freshness filtering
    are enforced exclusively by `BaseJobFetcher.run` and
    `app.services.job_ingestion_service.normalize_and_upsert_job`.
    """

    company_name: str
    USES_SHARED_NORMALIZER: bool = True

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if "run" in cls.__dict__:
            raise TypeError(
                f"{cls.__name__} cannot override BaseJobFetcher.run(); "
                "all connectors must use the shared central normalization pipeline."
            )

    @abstractmethod
    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[Sequence[RawJobPosting | NormalizedJob], int | None]:
        """Fetch active India job postings up to `limit` (0 = all available).

        Returns `(raw_jobs, total_available_on_portal)`.
        """

    async def run(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], CompanyTelemetry]:
        """Execute fetcher, apply central normalization & freshness gate, and record telemetry."""
        from app.services.job_ingestion_service import (
            is_stale_posting,
            normalize_raw_job,
            parse_posted_at,
        )

        started = time.perf_counter()
        try:
            raw_items, total_available = await self.fetch_jobs(client, limit=limit)
            raw_fetched_count = int(
                getattr(
                    self,
                    "_last_portal_fetched_count",
                    total_available if total_available is not None else len(raw_items),
                )
                or len(raw_items)
            )
            normalized_jobs: list[NormalizedJob] = []
            for item in raw_items:
                normalized = normalize_raw_job(item)
                if is_stale_posting(parse_posted_at(normalized.posted_at)):
                    continue
                normalized_jobs.append(normalized)

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            india_matched_count = int(len(raw_items))
            date_kept_count = int(len(normalized_jobs))
            status_override = getattr(self, "_last_status_override", None)
            msg_override = getattr(self, "_last_message_override", None)
            if status_override and msg_override and not normalized_jobs:
                return normalized_jobs, CompanyTelemetry(
                    company=self.company_name,
                    status=status_override,
                    jobs_fetched=0,
                    fetched=0,
                    india_matched=0,
                    total_available=0,
                    latency_ms=elapsed_ms,
                    error_message=msg_override,
                    diagnostic_code="deferred_waf",
                )
            status = "success" if normalized_jobs else "partial"
            if normalized_jobs:
                diag_msg = (
                    f"Fetched {raw_fetched_count} jobs; "
                    f"{india_matched_count} matched India; "
                    f"{date_kept_count} kept after date filter"
                )
            else:
                diag_msg = (
                    f"No active India openings — Fetched {raw_fetched_count} jobs; "
                    f"{india_matched_count} matched India; "
                    f"{date_kept_count} kept after date filter"
                )
            diag_code = "success" if normalized_jobs else classify_diagnostic_code(diag_msg)
            return normalized_jobs, CompanyTelemetry(
                company=self.company_name,
                status=status,
                jobs_fetched=date_kept_count,
                fetched=raw_fetched_count,
                india_matched=india_matched_count,
                total_available=total_available,
                latency_ms=elapsed_ms,
                error_message=None if normalized_jobs else diag_msg,
                diagnostic_code=diag_code,
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                url_str = str(exc.request.url) if exc.request else ""
                mark_host_rate_limited(
                    url_str,
                    retry_after_header=exc.response.headers.get("retry-after"),
                )
            diag_code = classify_diagnostic_code(exc)
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (403, 429):
                ct = (exc.response.headers.get("content-type") or "").lower()
                snippet = exc.response.text[:600].lower()
                is_waf_challenge = (
                    "text/html" in ct
                    or "just a moment" in snippet
                    or "__cf_chl" in snippet
                    or "<!doctype html" in snippet
                )
                if is_waf_challenge:
                    url_str = str(exc.request.url) if exc.request else "portal"
                    return [], CompanyTelemetry(
                        company=self.company_name,
                        status="error",
                        jobs_fetched=0,
                        fetched=0,
                        india_matched=0,
                        total_available=None,
                        latency_ms=elapsed_ms,
                        error_message=(
                            f"HTTP {exc.response.status_code} from {url_str} — blocked by portal"
                        ),
                        diagnostic_code=diag_code,
                    )
            return [], CompanyTelemetry(
                company=self.company_name,
                status="error",
                jobs_fetched=0,
                total_available=None,
                latency_ms=elapsed_ms,
                error_message=self._format_error(exc),
                diagnostic_code=diag_code,
            )

    @staticmethod
    def _format_error(exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            code = exc.response.status_code
            url_str = str(exc.request.url) if exc.request else "portal"
            if code == 404:
                return f"HTTP 404 from {url_str} — verify ats_slug"
            if code == 403:
                return f"HTTP 403 from {url_str} — blocked by portal"
            return f"HTTP {code} from {url_str}"
        if isinstance(exc, httpx.TimeoutException):
            return "Timeout after 10s"
        return f"{type(exc).__name__}: {str(exc)[:220]}"


# Backwards-compatible alias for existing connector imports
BaseCompanyFetcher = BaseJobFetcher
