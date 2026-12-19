import ipaddress
import json
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from fastapi import HTTPException, status

from app.config.companies_registry import (
    COMPANIES_BY_NAME,
    COMPANIES_BY_SLUG,
    COMPANIES_REGISTRY,
    CompanyConfig,
)
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_skills,
    normalize_india_locations,
    strip_html,
)

SHARED_ATS_DOMAINS: tuple[str, ...] = (
    "myworkdayjobs.com",
    "workday.com",
    "greenhouse.io",
    "lever.co",
    "smartrecruiters.com",
    "eightfold.ai",
    "oraclecloud.com",
    "turbohire.co",
    "icims.com",
    "ashbyhq.com",
    "successfactors.com",
    "phenompeople.com",
    "taleo.net",
    "darwinbox.in",
    "darwinbox.com",
    "workable.com",
    "keka.com",
    "zohorecruit.com",
    "zohorecruit.in",
    "freshteam.com",
)

# Extra corporate career domains beyond email domains (e.g., amazon.jobs, atoz.amazon, eternal.com)
EXTRA_CAREER_DOMAINS: dict[str, tuple[str, ...]] = {
    "amazon": ("amazon.jobs", "atoz.amazon"),
    "google": ("google.com", "about.google"),
    "goldman-sachs": ("gs.com", "goldmansachs.com"),
    "jpmorgan-chase": ("jpmorganchase.com", "jpmorgan.com", "jpmc.com"),
    "zomato": ("zomato.com", "eternal.com", "blinkit.com"),
    "walmart-global-tech": ("walmart.com", "walmart.wd5.myworkdayjobs.com"),
}


@dataclass
class UrlMetadataResult:
    reachable: bool
    suggested_title: str | None = None
    suggested_location: str | None = None
    detected_skills: list[str] | None = None
    detected_job_id: str | None = None
    note: str | None = None


def _is_private_or_local_host(hostname: str) -> bool:
    host = hostname.strip().lower()
    if host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
    except ValueError:
        return False


def _host_matches_domain(hostname: str, domain: str) -> bool:
    h = hostname.lower().rstrip(".")
    d = domain.lower().lstrip(".")
    return h == d or h.endswith(f".{d}")


def _company_own_domains(cfg: CompanyConfig) -> tuple[str, ...]:
    domains: list[str] = list(cfg.allowed_email_domains)
    if cfg.logo_domain:
        domains.append(cfg.logo_domain)
    if cfg.career_portal_url:
        portal_host = urlparse(cfg.career_portal_url).hostname
        if portal_host and not any(
            _host_matches_domain(portal_host, ats) for ats in SHARED_ATS_DOMAINS
        ):
            domains.append(portal_host)
    domains.extend(EXTRA_CAREER_DOMAINS.get(cfg.slug, ()))
    return tuple(dict.fromkeys(d.lower() for d in domains if d))


def resolve_company_config(slug: str | None, name: str | None) -> CompanyConfig | None:
    if slug and slug.strip().lower() in COMPANIES_BY_SLUG:
        return COMPANIES_BY_SLUG[slug.strip().lower()]
    if name and name.strip() in COMPANIES_BY_NAME:
        return COMPANIES_BY_NAME[name.strip()]
    return None


def validate_company_career_url(
    apply_url: str,
    company_slug: str | None,
    company_name: str,
) -> str:
    """Validate that `apply_url` is a safe HTTPS/HTTP career portal or ATS URL matching the company."""
    cleaned = apply_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Enter a valid HTTP/HTTPS career portal URL.",
        )

    host = parsed.hostname.lower()
    if _is_private_or_local_host(host):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Private or local URLs are not allowed.",
        )

    matches_ats = any(_host_matches_domain(host, ats) for ats in SHARED_ATS_DOMAINS)

    cfg = resolve_company_config(company_slug, company_name)
    if cfg is None:
        # Custom or auto-discovered company outside curated registry: ensure it does not spoof another company's domain
        for other in COMPANIES_REGISTRY:
            other_domains = _company_own_domains(other)
            if any(
                _host_matches_domain(host, d) and not (matches_ats and d in SHARED_ATS_DOMAINS and host != d)
                for d in other_domains
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"URL domain '{host}' belongs to {other.name}, not {company_name}.",
                )
        company_token = re.sub(r"[^a-z0-9]", "", company_name.lower())
        looks_like_career_url = bool(
            re.search(r"career|jobs|join|hiring|talent|work|apply", cleaned.lower())
            or (len(company_token) >= 3 and company_token in host.replace(".", ""))
        )
        if not matches_ats and not looks_like_career_url:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"URL '{host}' does not appear to be an official career page or ATS link "
                    f"for {company_name}."
                ),
            )
        return cleaned

    own_domains = _company_own_domains(cfg)

    # Check if URL belongs to a DIFFERENT supported company's direct corporate domain
    for other in COMPANIES_REGISTRY:
        if other.slug == cfg.slug:
            continue
        other_domains = _company_own_domains(other)
        if any(
            _host_matches_domain(host, d) and not (matches_ats and d in SHARED_ATS_DOMAINS and host != d)
            for d in other_domains
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"URL domain '{host}' appears to belong to {other.name}, "
                    f"not {cfg.name}."
                ),
            )

    matches_company = any(_host_matches_domain(host, d) for d in own_domains)

    if not matches_company and not matches_ats:
        expected = ", ".join(own_domains[:3])
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Career link domain '{host}' is not recognized as an official {cfg.name} "
                f"career portal ({expected}) or supported ATS platform."
            ),
        )

    # If the company is on a known Workday/Eightfold/TurboHire tenant, catch obvious tenant mismatch
    if host.endswith(".myworkdayjobs.com") and (cfg.stage_a_provider or cfg.ats_provider) == "workday":
        expected_tenant = str(cfg.ats_config.get("tenant") or "").lower()
        actual_tenant = host.split(".")[0].lower()
        if expected_tenant and actual_tenant != expected_tenant:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Workday tenant '{actual_tenant}' does not match {cfg.name}'s "
                    f"official Workday portal ('{expected_tenant}')."
                ),
            )

    return cleaned


def _clean_page_title(raw_title: str) -> str:
    text = re.sub(r"\s+", " ", raw_title).strip()
    # Strip trailing portal suffixes like " | Google Careers", " - Careers at Adobe"
    text = re.split(r"\s+[|\-–—]\s+(?:Careers|Jobs|Job Details|Google|Amazon|Microsoft|Adobe|Atlassian|Oracle|Salesforce|Visa|Mastercard|Target|Walmart|Qualcomm|PayPal|NVIDIA|Cisco|Intuit|Flipkart|PhonePe|Razorpay|Swiggy)\b", text, maxsplit=1, flags=re.I)[0]
    return text.strip(" -|–—")


def _extract_job_id_hint(url: str) -> str | None:
    patterns = [
        r"(R-\d{5,9})",
        r"(JR\d{5,9})",
        r"/jobs/(\d{5,12})",
        r"/job/([A-Za-z0-9_-]{5,24})",
        r"jobId=([A-Za-z0-9_-]{4,24})",
    ]
    for pat in patterns:
        m = re.search(pat, url, re.I)
        if m:
            return m.group(1)
    return None


async def inspect_career_url(
    apply_url: str,
    company_slug: str | None = None,
    company_name: str | None = None,
) -> UrlMetadataResult:
    """Best-effort fetch of job title, location, and skills from a career URL."""
    if company_slug or company_name:
        validate_company_career_url(apply_url, company_slug, company_name or company_slug or "")
    else:
        parsed = urlparse(apply_url.strip())
        if parsed.scheme not in ("http", "https") or not parsed.hostname or _is_private_or_local_host(parsed.hostname):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Enter a valid public HTTP/HTTPS URL.",
            )

    detected_job_id = _extract_job_id_hint(apply_url)

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(6.0, connect=4.0),
            follow_redirects=True,
            headers={
                **DEFAULT_HEADERS,
                "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
            },
        ) as client:
            resp = await client.get(apply_url.strip())
            final_host = (resp.url.host or "").lower()
            if final_host and _is_private_or_local_host(final_host):
                return UrlMetadataResult(
                    reachable=False,
                    detected_job_id=detected_job_id,
                    note="Redirected to non-public host; enter title manually.",
                )
            if resp.status_code >= 400:
                return UrlMetadataResult(
                    reachable=False,
                    detected_job_id=detected_job_id,
                    note=f"Portal returned HTTP {resp.status_code}; enter job title and location manually.",
                )

            html = resp.text[:400_000]
    except Exception:
        return UrlMetadataResult(
            reachable=False,
            detected_job_id=detected_job_id,
            note="Career portal blocked automated preview; enter job title and location manually.",
        )

    soup = BeautifulSoup(html, "html.parser")
    suggested_title: str | None = None
    suggested_location: str | None = None
    desc_text = ""

    # 1. Check JSON-LD JobPosting schema
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = (script.string or "").strip()
        if not raw_json:
            continue
        try:
            data = json.loads(raw_json)
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("@type") or "").lower()
            if "jobposting" in item_type:
                if item.get("title"):
                    suggested_title = str(item["title"]).strip()
                if item.get("description"):
                    desc_text = strip_html(str(item["description"]))[:2500]
                jl = item.get("jobLocation")
                locs_raw: list[str] = []
                for entry in (jl if isinstance(jl, list) else [jl]):
                    if isinstance(entry, dict):
                        addr = entry.get("address")
                        if isinstance(addr, dict):
                            city = str(addr.get("addressLocality") or "").strip()
                            country = str(addr.get("addressCountry") or "").strip()
                            if city or country:
                                locs_raw.append(", ".join(p for p in (city, country) if p))
                norm_locs = normalize_india_locations(locs_raw, filter_to_india=True)
                if norm_locs:
                    suggested_location = norm_locs[0].split(",")[0].strip()
                break

    # 2. Fallback to OpenGraph / <title>
    if not suggested_title:
        og_title = soup.find("meta", attrs={"property": "og:title"})
        if og_title and og_title.get("content"):
            cleaned = _clean_page_title(str(og_title["content"]))
            if cleaned and len(cleaned) >= 4:
                suggested_title = cleaned

    if not suggested_title and soup.title and soup.title.string:
        cleaned = _clean_page_title(soup.title.string)
        if cleaned and len(cleaned) >= 4 and "just a moment" not in cleaned.lower():
            suggested_title = cleaned

    if not desc_text:
        og_desc = soup.find("meta", attrs={"property": "og:description"}) or soup.find(
            "meta", attrs={"name": "description"}
        )
        if og_desc and og_desc.get("content"):
            desc_text = str(og_desc["content"])

    skills = extract_skills(suggested_title, desc_text)
    return UrlMetadataResult(
        reachable=True,
        suggested_title=suggested_title,
        suggested_location=suggested_location,
        detected_skills=skills,
        detected_job_id=detected_job_id,
        note=(
            "Auto-filled from career posting."
            if suggested_title
            else "Portal loaded without structured title; please enter the job title."
        ),
    )
