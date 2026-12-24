from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.core.config import get_settings

REGISTRY_JSON_PATH = Path(__file__).resolve().parents[1] / "fetchers" / "companies_registry.json"

ATSType = Literal[
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workable",
    "workday",
    "amazon",
    "zwayam",
    "zohorecruit",
    "recruitee",
    "rippling",
    "bamboohr",
    "successfactors",
    "manatal",
    "gem",
    "recruiterbox",
    "pinpoint",
    "teamtailor",
    "personio",
    "atlassian",
    "keka",
    "urbancompany",
    "playwright_workday",
    "scout_indexed",
    "manual",
    "ai_scout",
]

ATSProvider = Literal[
    "greenhouse",
    "lever",
    "ashby",
    "smartrecruiters",
    "workable",
    "zwayam",
    "zohorecruit",
    "recruitee",
    "rippling",
    "bamboohr",
    "successfactors",
    "manatal",
    "gem",
    "recruiterbox",
    "pinpoint",
    "teamtailor",
    "personio",
    "atlassian",
    "keka",
    "urbancompany",
    "playwright_workday",
    "scout_indexed",
    "ai_scout",
    "workday",
    "phenom",
    "eightfold",
    "oracle_cloud",
    "custom",
]


@dataclass(frozen=True)
class CompanyConfig:
    """Data-driven configuration loaded from `backend/app/fetchers/companies_registry.json`."""

    name: str
    slug: str
    ats_type: ATSType
    ats_board_token: str | None = None
    tier: str = "top_25"
    active: bool = True
    ats_provider: ATSProvider = "ai_scout"
    ats_config: dict[str, Any] = field(default_factory=dict)
    allowed_email_domains: tuple[str, ...] = ()
    career_portal_url: str = ""
    brand_color: str = "#4F46E5"
    logo_domain: str = ""
    stage_a_provider: str | None = None
    stage_a_config: dict[str, Any] = field(default_factory=dict)

    @property
    def corporate_domains(self) -> tuple[str, ...]:
        return self.allowed_email_domains

    @property
    def careers_url(self) -> str:
        return self.career_portal_url

    @property
    def logo_url(self) -> str:
        domain = self.logo_domain or (
            self.allowed_email_domains[0] if self.allowed_email_domains else ""
        )
        if not domain:
            return ""
        return f"https://www.google.com/s2/favicons?domain={domain}&sz=128"


def _entry_to_config(raw: dict[str, Any]) -> CompanyConfig:
    ats_type: ATSType = str(raw.get("ats_type") or "ai_scout").strip().lower()  # type: ignore[assignment]
    board_token = raw.get("ats_board_token")
    stage_a_provider = raw.get("stage_a_provider")
    stage_a_config = dict(raw.get("stage_a_config") or {})

    ats_config = dict(stage_a_config)
    if ats_type == "greenhouse" and board_token:
        ats_config.setdefault("board_token", str(board_token))
    elif ats_type == "lever" and board_token:
        ats_config.setdefault("company_slug", str(board_token))
    elif ats_type == "smartrecruiters" and board_token:
        ats_config.setdefault("company_id", str(board_token))
    elif ats_type in ("ashby", "workable") and board_token:
        ats_config.setdefault("board_token", str(board_token))

    domains = tuple(
        str(d).strip().lower()
        for d in (raw.get("corporate_domains") or raw.get("allowed_email_domains") or [])
        if str(d).strip()
    )
    careers_url = str(raw.get("careers_url") or raw.get("career_portal_url") or "").strip()
    logo_domain = str(raw.get("logo_domain") or (domains[0] if domains else "")).strip()

    return CompanyConfig(
        name=str(raw["name"]).strip(),
        slug=str(raw["slug"]).strip().lower(),
        ats_type=ats_type,
        ats_board_token=str(board_token).strip() if board_token else None,
        tier=str(raw.get("tier") or "top_25").strip().lower(),
        active=bool(raw.get("active", True)),
        ats_provider=ats_type,
        ats_config=ats_config,
        allowed_email_domains=domains,
        career_portal_url=careers_url,
        brand_color=str(raw.get("brand_color") or "#4F46E5").strip(),
        logo_domain=logo_domain,
        stage_a_provider=str(stage_a_provider).strip() if stage_a_provider else None,
        stage_a_config=stage_a_config,
    )


def load_companies_registry(
    *,
    scope: str | None = None,
    include_inactive: bool = False,
) -> list[CompanyConfig]:
    """Load companies dynamically from `companies_registry.json` filtered by `INGESTION_SCOPE`."""
    raw_items = json.loads(REGISTRY_JSON_PATH.read_text(encoding="utf-8"))
    target_scope = (scope or get_settings().ingestion_scope or "top_25").strip().lower()

    configs: list[CompanyConfig] = []
    for raw in raw_items:
        cfg = _entry_to_config(raw)
        if not include_inactive and not cfg.active:
            continue
        if target_scope == "top_25" and cfg.tier != "top_25":
            continue
        configs.append(cfg)
    return configs


COMPANIES_REGISTRY: list[CompanyConfig] = load_companies_registry(scope="all_india")
COMPANIES_BY_SLUG: dict[str, CompanyConfig] = {c.slug: c for c in COMPANIES_REGISTRY}
COMPANIES_BY_NAME: dict[str, CompanyConfig] = {c.name: c for c in COMPANIES_REGISTRY}


def reload_companies_registry(scope: str | None = None) -> list[CompanyConfig]:
    """Reload module-level registry caches from `companies_registry.json`."""
    global COMPANIES_REGISTRY, COMPANIES_BY_SLUG, COMPANIES_BY_NAME
    COMPANIES_REGISTRY = load_companies_registry(scope=scope or "all_india")
    COMPANIES_BY_SLUG = {c.slug: c for c in COMPANIES_REGISTRY}
    COMPANIES_BY_NAME = {c.name: c for c in COMPANIES_REGISTRY}
    return COMPANIES_REGISTRY


def get_company_by_slug(slug: str) -> CompanyConfig | None:
    return COMPANIES_BY_SLUG.get(slug.strip().lower())


def get_company_by_name(name: str) -> CompanyConfig | None:
    return COMPANIES_BY_NAME.get(name.strip())
