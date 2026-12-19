from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.config.companies_registry import CompanyConfig
from app.core.config import get_settings
from app.db.models import Company, Job
from app.db.session import AsyncSessionLocal
from app.fetchers.adapters import (
    AtlassianFetcher,
    EightfoldAdapter,
    FlipkartFetcher,
    GoldmanSachsFetcher,
    IntuitFetcher,
    OracleCloudAdapter,
    PhenomAdapter,
    PhonePeFetcher,
    TurboHireAdapter,
    UberFetcher,
    WorkdayAdapter,
)
from app.fetchers.amazon import AmazonFetcher
from app.fetchers.base import BaseJobFetcher
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.google import GoogleFetcher
from app.fetchers.location_filter import is_india_or_india_remote
from app.fetchers.microsoft import MicrosoftFetcher
from app.fetchers.oracle import OracleFetcher
from app.fetchers.salesforce import SalesforceFetcher
from app.fetchers.walkin_parser import parse_walkin_date_value
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob, RawJobPosting

logger = logging.getLogger(__name__)
settings = get_settings()

# Stage B LLM concurrency & per-run safety cap
_LLM_MAX_NEW_EXTRACTIONS_PER_COMPANY = 20


class AIExtractedJob(BaseModel):
    """Structured Gemini extraction output enforced via response_schema."""

    external_job_id: str
    title: str
    is_india_role: bool
    city: str
    min_experience_years: int = Field(
        description="Minimum years strictly from Basic / Minimum Qualifications, never Preferred skills."
    )
    max_experience_years: int | None = None
    required_skills: list[str] = Field(default_factory=list)
    posted_days_ago: int | None = None
    is_walkin: bool = False
    walkin_date: str | None = Field(
        default=None, description="ISO date YYYY-MM-DD if a walk-in interview drive is announced."
    )
    walkin_time_slot: str | None = None
    walkin_venue: str | None = None
    walkin_city: str | None = None


def compute_content_hash(
    *,
    external_job_id: str,
    title: str,
    description: str | None = None,
    locations: list[str] | None = None,
    apply_url: str = "",
    raw_experience_text: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 fingerprint over raw job content."""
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


def _build_stage_a_connector(cfg: CompanyConfig) -> BaseJobFetcher | None:
    """Resolve deterministic Stage A portal connector for flagship companies."""
    provider = (cfg.stage_a_provider or "").strip().lower()
    if not provider:
        return None

    # Build a synthetic CompanyConfig exposing stage_a_config for legacy portal adapters
    stage_cfg = CompanyConfig(
        name=cfg.name,
        slug=cfg.slug,
        ats_type=cfg.ats_type,
        ats_board_token=cfg.ats_board_token,
        tier=cfg.tier,
        active=cfg.active,
        ats_provider=provider,  # type: ignore[arg-type]
        ats_config=dict(cfg.stage_a_config or cfg.ats_config),
        allowed_email_domains=cfg.allowed_email_domains,
        career_portal_url=cfg.career_portal_url,
        brand_color=cfg.brand_color,
        logo_domain=cfg.logo_domain,
    )

    if provider == "workday":
        return WorkdayAdapter(stage_cfg)
    if provider == "phenom":
        return PhenomAdapter(stage_cfg)
    if provider == "eightfold":
        return EightfoldAdapter(stage_cfg)
    if provider == "oracle_cloud":
        return OracleCloudAdapter(stage_cfg)
    if provider == "turbohire":
        return TurboHireAdapter(stage_cfg)

    custom_key = str(stage_cfg.ats_config.get("custom_key") or cfg.slug)
    custom_map: dict[str, BaseJobFetcher] = {
        "google": GoogleFetcher(),
        "amazon": AmazonFetcher(),
        "microsoft": MicrosoftFetcher(),
        "salesforce": SalesforceFetcher(),
        "oracle": OracleFetcher(),
        "atlassian": AtlassianFetcher(stage_cfg),
        "uber": UberFetcher(stage_cfg),
        "intuit": IntuitFetcher(stage_cfg),
        "goldman_sachs": GoldmanSachsFetcher(stage_cfg),
        "flipkart": FlipkartFetcher(stage_cfg),
        "phonepe": PhonePeFetcher(stage_cfg),
    }
    return custom_map.get(custom_key)


class AIJobScout(BaseJobFetcher):
    """Two-stage Hybrid AI Career-Page Agent for flagship & custom portals.

    Stage A: Deterministic fetch (specialized portal connector or JSON-LD/HTML scraper)
             + SHA-256 `content_hash` cache check against PostgreSQL.
    Stage B: Optional Google GenAI (`google-genai`) structured JSON extraction ONLY for
             new/changed job descriptions when `GEMINI_API_KEY` is configured, falling
             back cleanly to deterministic `extract_experience_range` otherwise.
    """

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self._stage_a = _build_stage_a_connector(config)

    async def _load_existing_hashes(self) -> dict[str, str]:
        try:
            async with AsyncSessionLocal() as session:
                rows = (
                    await session.execute(
                        select(Job.external_job_id, Job.content_hash)
                        .join(Company, Job.company_id == Company.id)
                        .where(Company.slug == self.config.slug, Job.content_hash.is_not(None))
                    )
                ).all()
                return {ext_id: h for ext_id, h in rows if h}
        except Exception:
            return {}

    async def _stage_a_generic_html(
        self,
        client: httpx.AsyncClient,
        limit: int,
    ) -> tuple[list[RawJobPosting], int | None]:
        """Generic Stage A HTML/JSON-LD crawler for future `ai_scout` portals."""
        if not self.config.careers_url:
            return [], 0

        resp = await request_with_retry(
            client,
            "GET",
            self.config.careers_url,
            max_retries=1,
            timeout=httpx.Timeout(10.0, connect=5.0),
            headers={
                **DEFAULT_HEADERS,
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            },
        )
        soup = BeautifulSoup(resp.text[:500_000], "html.parser")
        jobs: list[RawJobPosting] = []
        seen_ids: set[str] = set()

        # 1. Inspect embedded JSON-LD JobPosting blocks
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            raw_txt = script.string or script.get_text() or ""
            if not raw_txt.strip():
                continue
            try:
                data = json.loads(raw_txt)
            except json.JSONDecodeError:
                continue
            entries = data if isinstance(data, list) else [data]
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("@type") != "JobPosting":
                    continue
                title = str(entry.get("title") or "").strip()
                if not title:
                    continue
                loc_str = json.dumps(entry.get("jobLocation") or "")
                if loc_str and not is_india_or_india_remote(loc_str):
                    continue
                ext_id = str(
                    (entry.get("identifier") or {}).get("value")
                    if isinstance(entry.get("identifier"), dict)
                    else entry.get("identifier") or entry.get("url") or title
                ).strip()[:120]
                if not ext_id or ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)
                apply_url = str(entry.get("url") or self.config.careers_url).strip()
                desc = strip_html(str(entry.get("description") or ""))[:6000]
                jobs.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        description=desc or None,
                        locations=normalize_india_locations([loc_str or "India"], filter_to_india=True)
                        or ["India"],
                        workplace_type=normalize_workplace_type(
                            str(entry.get("jobLocationType") or ""), title, desc[:400]
                        ),
                        apply_url=apply_url,
                        posted_at=parse_date_to_iso(entry.get("datePosted")),
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    break

        # 2. Strict anchor scan: ONLY accept links pointing to real ATS / requisition URLs
        # (never scrape arbitrary /careers/* marketing, FAQ, benefit, or CTA links).
        if not jobs:
            _real_job_url_re = re.compile(
                r"(?:jobs\.smartrecruiters\.com|greenhouse\.io|gh_jid=|jobs\.lever\.co|jobs\.ashbyhq\.com|myworkdayjobs\.com|"
                r"linkedin\.com/jobs/view/|jobs\.standardchartered\.com/job/|/jobs?/\d+|/requisition/|/position/|"
                r"careers\.mediatek\.com/jobs/[A-Z0-9-]+|icims\.com/jobs/\d+|taleo\.net/.*job|successfactors\.com/.*job|"
                r"breezy\.hr/p/|workable\.com/.*j/|recruitee\.com/o/|bamboohr\.com/careers/\d+|"
                r"keka\.com/.*job|zohorecruit\.com/.*job|freshteam\.com/.*job|darwinbox\.in/.*/open/|"
                r"turbohire\.co/job/publicjobs/|rippling\.com/.*jobs/|"
                r"/(?:noida|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|kolkata|kochi|ahmedabad|delhi)/)",
                re.I,
            )
            _cta_title_re = re.compile(
                r"^(?:apply\s*(?:now|here|today)?|learn\s+more.*|know\s+more.*|read\s+more.*|see\s+more.*|view\s+more.*|"
                r"explore\s+.*|search\s+.*|view\s+(?:all\s+)?(?:open|jobs?|roles?|positions?).*|see\s+(?:all\s+)?(?:open|jobs?|roles?|positions?).*|"
                r"open\s+(?:roles?|positions?)|current\s+openings?|login|sign\s+in)$",
                re.I,
            )
            for anchor in soup.find_all("a", href=True):
                href = str(anchor["href"]).strip()
                text = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip()
                if len(text) < 8 or len(text) > 140:
                    continue
                if _cta_title_re.match(text):
                    continue
                full_url = urljoin(self.config.careers_url, href)
                if not _real_job_url_re.search(full_url):
                    continue
                ext_id = hashlib.sha1(full_url.encode("utf-8")).hexdigest()[:16]
                if ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)
                jobs.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=text,
                        description=None,
                        locations=["India"],
                        workplace_type=normalize_workplace_type(None, text),
                        apply_url=full_url,
                        posted_at=None,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    break

        self._last_portal_fetched_count = len(jobs)
        return jobs, len(jobs)

    async def _extract_with_gemini(
        self,
        raw: RawJobPosting,
    ) -> AIExtractedJob | None:
        """Stage B structured extraction via google-genai when GEMINI_API_KEY is configured."""
        if not settings.gemini_api_key:
            return None
        try:
            from google import genai
            from google.genai import types
        except ImportError:
            return None

        prompt = (
            f"Extract structured Indian job metadata for company '{self.company_name}'.\n"
            "Rules:\n"
            "1. Extract min_experience_years STRICTLY from Basic / Minimum Qualifications, NEVER from Preferred/Nice-to-Have skills.\n"
            "2. Respect seniority floor (Intern/Entry=0, Junior=0-2, Mid=2-5, Senior>=4, Staff/Principal>=8).\n"
            "3. Set is_india_role=true only if located in India or Remote India.\n"
            "4. Set is_walkin=true if it announces a walk-in interview or hiring drive, extracting walkin_date (YYYY-MM-DD), walkin_time_slot, walkin_venue, and walkin_city.\n\n"
            f"external_job_id: {raw.external_job_id}\n"
            f"title: {raw.title}\n"
            f"locations: {raw.locations}\n"
            f"raw_experience: {raw.raw_experience_text}\n"
            f"text: {(raw.description or '')[:3500]}\n"
        )

        def _sync_call() -> AIExtractedJob | None:
            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=AIExtractedJob,
                    temperature=0.0,
                ),
            )
            if not resp.text:
                return None
            return AIExtractedJob.model_validate_json(resp.text)

        try:
            return await asyncio.to_thread(_sync_call)
        except Exception as exc:
            logger.debug("Gemini extraction skipped for %s/%s: %s", self.company_name, raw.external_job_id, exc)
            return None

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[RawJobPosting], int | None]:
        # Stage A: Deterministic fetch
        stage_items: list[RawJobPosting | NormalizedJob]
        total_available: int | None = None

        if self._stage_a is not None:
            stage_items, total_available = await self._stage_a.fetch_jobs(client, limit=limit)
            raw_fetched = getattr(
                self._stage_a,
                "_last_portal_fetched_count",
                total_available if total_available is not None else len(stage_items),
            )
            self._last_portal_fetched_count = raw_fetched
        else:
            stage_items, total_available = await self._stage_a_generic_html(client, limit=limit)

        existing_hashes = await self._load_existing_hashes()

        results: list[RawJobPosting] = []
        llm_calls = 0

        for item in stage_items:
            if isinstance(item, RawJobPosting):
                raw = item
            else:
                raw = RawJobPosting(
                    external_job_id=item.external_job_id,
                    company_name=item.company_name,
                    title=item.title,
                    description=item.description,
                    locations=list(item.locations or ["India"]),
                    workplace_type=item.workplace_type,
                    raw_experience_text=item.experience_range,
                    raw_metadata={"experience_range": item.experience_range} if item.experience_range else {},
                    skills_hint=list(item.skills or []),
                    apply_url=item.apply_url,
                    posted_at=item.posted_at,
                )

            # Enforce India location check
            locs = raw.locations or ["India"]
            if locs and not any(is_india_or_india_remote(loc) for loc in locs):
                # Allow if generic "India" wasn't filtered out by upstream country query
                if not (len(locs) == 1 and locs[0].lower() == "india"):
                    continue

            c_hash = compute_content_hash(
                external_job_id=raw.external_job_id,
                title=raw.title,
                description=raw.description,
                locations=raw.locations,
                apply_url=raw.apply_url,
                raw_experience_text=raw.raw_experience_text,
            )

            prev_hash = existing_hashes.get(raw.external_job_id)
            raw_meta = dict(raw.raw_metadata or {})
            raw_meta["content_hash"] = c_hash

            # Stage B: Skip LLM completely when content_hash is unchanged in PostgreSQL
            if (
                prev_hash != c_hash
                and settings.gemini_api_key
                and llm_calls < _LLM_MAX_NEW_EXTRACTIONS_PER_COMPANY
                and (raw.description or raw.raw_experience_text)
            ):
                llm_calls += 1
                ai_out = await self._extract_with_gemini(raw)
                if ai_out is not None:
                    if not ai_out.is_india_role:
                        continue
                    # Merge AI-extracted experience/skills into raw_metadata so post-AI normalizer enforces floors
                    raw_meta["min_experience_years"] = ai_out.min_experience_years
                    if ai_out.max_experience_years is not None:
                        raw_meta["max_experience_years"] = ai_out.max_experience_years
                    merged_hints = list(
                        dict.fromkeys([*(raw.skills_hint or []), *(ai_out.required_skills or [])])
                    )[:10]
                    posted_at = raw.posted_at
                    if posted_at is None and ai_out.posted_days_ago is not None:
                        posted_at = (
                            datetime.now(timezone.utc) - timedelta(days=max(0, ai_out.posted_days_ago))
                        ).strftime("%Y-%m-%d")
                    city_locs = (
                        normalize_india_locations([f"{ai_out.city}, India"], filter_to_india=True)
                        if ai_out.city
                        else raw.locations
                    )
                    raw = RawJobPosting(
                        external_job_id=raw.external_job_id,
                        company_name=self.company_name,
                        title=ai_out.title or raw.title,
                        description=raw.description,
                        locations=city_locs or raw.locations or ["India"],
                        workplace_type=raw.workplace_type,
                        raw_experience_text=raw.raw_experience_text,
                        raw_metadata=raw_meta,
                        skills_hint=merged_hints,
                        apply_url=raw.apply_url,
                        posted_at=posted_at,
                        content_hash=c_hash,
                        is_walkin=bool(raw.is_walkin or ai_out.is_walkin),
                        walkin_date=raw.walkin_date or parse_walkin_date_value(ai_out.walkin_date),
                        walkin_time_slot=raw.walkin_time_slot or ai_out.walkin_time_slot,
                        walkin_venue=raw.walkin_venue or ai_out.walkin_venue,
                        walkin_city=raw.walkin_city or ai_out.walkin_city,
                        walkin_documents_required=raw.walkin_documents_required,
                        walkin_poc_details=raw.walkin_poc_details,
                    )
                    results.append(raw)
                    continue

            # Deterministic fallback / unchanged cache path
            parsed_det = extract_experience_range(
                title=raw.title,
                description=raw.description,
                raw_metadata=raw_meta or raw.raw_experience_text,
            )
            if parsed_det.experience_label and not raw.raw_experience_text:
                raw_meta.setdefault("experience_range", parsed_det.experience_label)

            results.append(
                RawJobPosting(
                    external_job_id=raw.external_job_id,
                    company_name=self.company_name,
                    title=raw.title,
                    description=raw.description,
                    locations=raw.locations,
                    workplace_type=raw.workplace_type,
                    raw_experience_text=raw.raw_experience_text or parsed_det.experience_label,
                    raw_metadata=raw_meta,
                    skills_hint=raw.skills_hint,
                    apply_url=raw.apply_url,
                    posted_at=raw.posted_at,
                    content_hash=c_hash,
                )
            )

        return results, total_available if total_available is not None else len(results)
