"""On-demand & batch full job description hydrator across ATS APIs and HTML pages."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import html as html_lib
import json
import logging
import re
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.companies_registry import COMPANIES_BY_SLUG
from app.db.models import Company, Job
from app.fetchers.experience_parser import extract_experience_range
from app.fetchers.utils import DEFAULT_HEADERS, extract_skills

logger = logging.getLogger(__name__)

_PLACEHOLDER_PATTERNS: tuple[str, ...] = (
    "full role summary is hosted on",
    "click review original",
    "hosted on the official career portal",
    "view full description on",
    "unable to auto-load full description",
)

_BOT_CHALLENGE_RE = re.compile(
    r"(?:cf-turnstile|challenge-platform|verify\s+you\s+are\s+human|g-recaptcha|h-captcha|attention\s+required!\s*\|\s*cloudflare)",
    re.IGNORECASE,
)

_ORACLE_CLOUD_JOB_URL_RE = re.compile(
    r"https?://([^/]+)/hcmUI/CandidateExperience/[^/]+/sites/([^/]+)/job/([^/?#]+)",
    re.IGNORECASE,
)

HYDRATION_TIMEOUT_SECONDS = 4.0
_HYDRATION_FAILURE_COOLDOWN = timedelta(hours=24)
_HYDRATION_COOLDOWN_CACHE: dict[UUID, datetime] = {}


def should_attempt_hydration(job_id: UUID, *, now_utc: datetime | None = None) -> bool:
    """Return False if a hydration attempt for `job_id` failed/ran within the past 24 hours."""
    ref = now_utc or datetime.now(timezone.utc)
    ts = _HYDRATION_COOLDOWN_CACHE.get(job_id)
    if ts is None:
        return True
    if ref - ts >= _HYDRATION_FAILURE_COOLDOWN:
        _HYDRATION_COOLDOWN_CACHE.pop(job_id, None)
        return True
    return False


def mark_hydration_attempted(job_id: UUID, *, now_utc: datetime | None = None) -> None:
    """Record a hydration attempt timestamp for 24h failure/rate-limit cooldown."""
    ref = now_utc or datetime.now(timezone.utc)
    if len(_HYDRATION_COOLDOWN_CACHE) > 5000:
        expired = [k for k, v in _HYDRATION_COOLDOWN_CACHE.items() if ref - v >= _HYDRATION_FAILURE_COOLDOWN]
        for k in expired:
            _HYDRATION_COOLDOWN_CACHE.pop(k, None)
    _HYDRATION_COOLDOWN_CACHE[job_id] = ref


def clear_hydration_cooldown(job_id: UUID) -> None:
    """Clear cooldown once a job description has been successfully persisted."""
    _HYDRATION_COOLDOWN_CACHE.pop(job_id, None)


def is_placeholder_description(text: str | None) -> bool:
    """Return True when a job description is missing, stubbed, or placeholder text."""
    if not text:
        return True
    cleaned = text.strip()
    if len(cleaned) < 120:
        return True
    low = cleaned.lower()
    return any(pat in low for pat in _PLACEHOLDER_PATTERNS)


def is_truncated_teaser_description(job: Job) -> bool:
    """Return True for placeholder descriptions OR Zwayam / Zoho Recruit / Oracle Cloud truncated teasers."""
    if is_placeholder_description(job.description):
        return True
    url = (job.apply_url or "").lower()
    desc = (job.description or "").strip()
    if "/jobview/" in url and len(desc) <= 350:
        return True
    if "hcmui/candidateexperience" in url and len(desc) < 600:
        return True
    if "zohorecruit" in url or "careers.zohocorp.com" in url:
        if desc.endswith("...") and len(desc) <= 260:
            return True
    return False


def clean_html_preserving_formatting(raw_html: str | None) -> str:
    """Convert raw or entity-escaped HTML into clean formatted text preserving paragraphs & bullets."""
    if not raw_html or not raw_html.strip():
        return ""
    text = raw_html.strip()
    for _ in range(2):
        unescaped = html_lib.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    if "<" in text and ">" in text:
        soup = BeautifulSoup(text, "html.parser")
        for tag in soup.find_all(["script", "style", "noscript", "nav", "header", "footer", "svg"]):
            tag.decompose()
        for h in soup.find_all(["h1", "h2", "h3", "h4"]):
            h.insert_before("\n\n")
            h.insert_after("\n")
        for li in soup.find_all("li"):
            li.insert_before("\n• ")
        for br in soup.find_all("br"):
            br.replace_with("\n")
        for blk in soup.find_all(["p", "div", "section", "ul", "ol"]):
            blk.insert_after("\n\n")
        text = html_lib.unescape(soup.get_text(" ", strip=False))

    text = text.replace("\x00", "").replace("\xa0", " ")
    text = re.sub(r"<[a-z/][^>]*$", "", text, flags=re.IGNORECASE)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out_lines: list[str] = []
    blank_run = 0
    for ln in lines:
        if ln == "•":
            continue
        if ln.startswith("• ") and ln[2:].strip() == "":
            continue
        if not ln:
            blank_run += 1
            if blank_run <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_run = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _combine_sections(sections: list[tuple[str | None, str | None]]) -> str:
    parts: list[str] = []
    for heading, body in sections:
        clean_body = clean_html_preserving_formatting(body)
        if not clean_body:
            continue
        if heading:
            parts.append(f"{heading}\n{clean_body}")
        else:
            parts.append(clean_body)
    return "\n\n".join(parts).strip()


def _extract_json_ld_job_posting(html: str) -> str:
    """Extract clean description & qualifications from JSON-LD JobPosting schema if present."""
    if not html or "JobPosting" not in html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw_json = (script.string or script.get_text() or "").strip()
        if not raw_json:
            continue
        try:
            parsed = json.loads(raw_json)
        except Exception:
            continue

        candidates: list[dict[str, Any]] = []
        if isinstance(parsed, dict):
            if isinstance(parsed.get("@graph"), list):
                candidates.extend(x for x in parsed["@graph"] if isinstance(x, dict))
            else:
                candidates.append(parsed)
        elif isinstance(parsed, list):
            candidates.extend(x for x in parsed if isinstance(x, dict))

        for item in candidates:
            jtype = item.get("@type")
            is_job = jtype == "JobPosting" or (isinstance(jtype, list) and "JobPosting" in jtype)
            if not is_job:
                continue
            desc = item.get("description")
            quals = item.get("qualifications")
            resp = item.get("responsibilities")
            combined = _combine_sections(
                [
                    (None, str(desc) if desc else None),
                    ("Responsibilities", str(resp) if resp else None),
                    ("Qualifications", str(quals) if quals else None),
                ]
            )
            if not is_placeholder_description(combined):
                return combined
    return ""


async def _hydrate_amazon(
    client: httpx.AsyncClient,
    job: Job,
    headers: dict[str, str],
) -> str:
    ext_id = (job.external_job_id or "").strip()
    if ext_id:
        try:
            resp = await client.get(
                "https://www.amazon.jobs/en/search.json",
                params={"base_query": ext_id, "result_limit": 5},
                headers={**headers, "Accept": "application/json"},
            )
            if resp.status_code == 200:
                data = resp.json()
                for row in data.get("jobs") or []:
                    row_id = str(row.get("id_icims") or row.get("id") or "").strip()
                    if row_id == ext_id or ext_id in str(row.get("job_path") or ""):
                        combined = _combine_sections(
                            [
                                (None, row.get("description") or row.get("description_short")),
                                ("Basic Qualifications", row.get("basic_qualifications")),
                                ("Preferred Qualifications", row.get("preferred_qualifications")),
                            ]
                        )
                        if not is_placeholder_description(combined):
                            return combined
        except Exception as exc:
            logger.debug("Amazon search.json hydration failed for %s: %s", ext_id, exc)

        # Fallback: individual Amazon .json endpoint
        try:
            r_json = await client.get(
                f"https://www.amazon.jobs/en/jobs/{ext_id}.json",
                headers={**headers, "Accept": "application/json"},
            )
            if r_json.status_code == 200 and "json" in r_json.headers.get("content-type", ""):
                row = r_json.json()
                combined = _combine_sections(
                    [
                        (None, row.get("description") or row.get("description_short")),
                        ("Basic Qualifications", row.get("basic_qualifications")),
                        ("Preferred Qualifications", row.get("preferred_qualifications")),
                    ]
                )
                if not is_placeholder_description(combined):
                    return combined
        except Exception:
            pass
    return ""


async def _hydrate_greenhouse(
    client: httpx.AsyncClient,
    job: Job,
    board_token: str | None,
    headers: dict[str, str],
) -> str:
    url = (job.apply_url or "").strip()
    token = (board_token or "").strip()
    job_id = (job.external_job_id or "").strip()

    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    if "greenhouse.io" in parsed.netloc.lower() and len(path_parts) >= 3 and path_parts[1] == "jobs":
        token = path_parts[0]
        job_id = path_parts[2]
    qs = parse_qs(parsed.query)
    if "gh_jid" in qs and qs["gh_jid"]:
        job_id = qs["gh_jid"][0]

    if not token or not job_id:
        return ""
    try:
        r = await client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}",
            headers={**headers, "Accept": "application/json"},
        )
        if r.status_code == 200:
            content = r.json().get("content")
            clean = clean_html_preserving_formatting(str(content or ""))
            if not is_placeholder_description(clean):
                return clean
    except Exception as exc:
        logger.debug("Greenhouse hydration failed (%s/%s): %s", token, job_id, exc)
    return ""


async def _hydrate_lever(
    client: httpx.AsyncClient,
    job: Job,
    board_token: str | None,
    headers: dict[str, str],
) -> str:
    url = (job.apply_url or "").strip()
    token = (board_token or "").strip()
    job_id = (job.external_job_id or "").strip()

    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    if "lever.co" in parsed.netloc.lower() and len(path_parts) >= 2:
        token = path_parts[0]
        job_id = path_parts[1]

    if not token or not job_id:
        return ""
    try:
        r = await client.get(
            f"https://api.lever.co/v0/postings/{token}/{job_id}",
            headers={**headers, "Accept": "application/json"},
        )
        if r.status_code == 200:
            data = r.json()
            sections: list[tuple[str | None, str | None]] = [
                (None, data.get("description") or data.get("descriptionPlain")),
            ]
            for lst in data.get("lists") or []:
                if isinstance(lst, dict):
                    sections.append((str(lst.get("text") or "Details"), str(lst.get("content") or "")))
            if data.get("additional"):
                sections.append(("Additional Information", str(data.get("additional"))))
            clean = _combine_sections(sections)
            if not is_placeholder_description(clean):
                return clean
    except Exception as exc:
        logger.debug("Lever hydration failed (%s/%s): %s", token, job_id, exc)
    return ""


async def _hydrate_smartrecruiters(
    client: httpx.AsyncClient,
    job: Job,
    board_token: str | None,
    headers: dict[str, str],
) -> str:
    url = (job.apply_url or "").strip()
    token = (board_token or "").strip()
    posting_id = (job.external_job_id or "").strip()

    parsed = urlparse(url)
    path_parts = [p for p in parsed.path.split("/") if p]
    if "smartrecruiters.com" in parsed.netloc.lower() and len(path_parts) >= 2:
        token = path_parts[0]
        posting_id = path_parts[1].split("-")[0] if "-" in path_parts[1] and path_parts[1].split("-")[0].isdigit() else path_parts[1]

    if not token or not posting_id:
        return ""
    try:
        r = await client.get(
            f"https://api.smartrecruiters.com/v1/companies/{token}/postings/{posting_id}",
            headers={**headers, "Accept": "application/json"},
        )
        if r.status_code == 200:
            sec_obj = ((r.json().get("jobAd") or {}).get("sections") or {})
            sections: list[tuple[str | None, str | None]] = []
            for key, label in (
                ("companyDescription", "About the Company"),
                ("jobDescription", None),
                ("qualifications", "Qualifications"),
                ("additionalInformation", "Additional Information"),
            ):
                blk = sec_obj.get(key)
                if isinstance(blk, dict) and blk.get("text"):
                    sections.append((label, str(blk["text"])))
            clean = _combine_sections(sections)
            if not is_placeholder_description(clean):
                return clean
    except Exception as exc:
        logger.debug("SmartRecruiters hydration failed (%s/%s): %s", token, posting_id, exc)
    return ""


async def _hydrate_workday(
    client: httpx.AsyncClient,
    job: Job,
    headers: dict[str, str],
) -> str:
    url = (job.apply_url or "").strip()
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    if "myworkdayjobs.com" not in host:
        return ""

    tenant = host.split(".")[0]
    clean_path = re.sub(r"/apply/?$", "", parsed.path.rstrip("/"))
    parts = [p for p in clean_path.split("/") if p]
    if not parts:
        return ""
    # Skip locale prefix (e.g. en-US) when extracting site + job path
    if re.match(r"^[a-z]{2}(?:-[A-Z]{2})?$", parts[0]) and len(parts) >= 2:
        site = parts[1]
        job_subpath = "/" + "/".join(parts[2:])
    else:
        site = parts[0]
        job_subpath = "/" + "/".join(parts[1:])

    cxs_url = f"https://{host}/wday/cxs/{tenant}/{site}{job_subpath}"
    try:
        r = await client.get(cxs_url, headers={**headers, "Accept": "application/json"})
        if r.status_code == 200 and "json" in r.headers.get("content-type", ""):
            info = r.json().get("jobPostingInfo") or {}
            clean = clean_html_preserving_formatting(str(info.get("jobDescription") or ""))
            if not is_placeholder_description(clean):
                return clean
    except Exception as exc:
        logger.debug("Workday CXS hydration failed (%s): %s", cxs_url, exc)
    return ""


def _google_slot_html(item: list[Any], idx: int) -> str:
    if len(item) <= idx or not item[idx]:
        return ""
    slot = item[idx]
    if isinstance(slot, list) and len(slot) > 1 and isinstance(slot[1], str):
        return slot[1]
    return slot if isinstance(slot, str) else ""


async def _hydrate_google(
    client: httpx.AsyncClient,
    job: Job,
    headers: dict[str, str],
) -> str:
    """Extract clean structured sections from Google Careers AF_initDataCallback JSON (ds:0)."""
    ext_id = (job.external_job_id or "").strip()
    url = (job.apply_url or "").strip()
    if not url and ext_id:
        url = f"https://www.google.com/about/careers/applications/jobs/results/{ext_id}"
    if not url or "google.com" not in url.lower():
        return ""

    try:
        r = await client.get(url, headers=headers)
        if r.status_code >= 400 or not r.text or _BOT_CHALLENGE_RE.search(r.text):
            return ""

        item: list[Any] | None = None
        for m in re.finditer(
            r"AF_initDataCallback\(\{key:\s*'([^']+)'.*?data:(\[.*?\])\s*,\s*sideChannel:",
            r.text,
            re.S,
        ):
            key, raw_data = m.group(1), m.group(2)
            if key != "ds:0" and (not ext_id or ext_id not in raw_data):
                continue
            try:
                parsed = json.loads(raw_data)
            except Exception:
                continue
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], list) and len(parsed[0]) >= 11:
                if not ext_id or str(parsed[0][0] or "") == ext_id or key == "ds:0":
                    item = parsed[0]
                    break

        if item is None:
            return ""

        about_html = _google_slot_html(item, 10)
        resp_html = _google_slot_html(item, 3)
        quals_html = _google_slot_html(item, 4)
        min_quals_html = _google_slot_html(item, 19)

        sections: list[tuple[str | None, str | None]] = [
            ("About the job", about_html),
            ("Responsibilities", resp_html),
        ]
        if quals_html:
            sections.append((None, quals_html))
        elif min_quals_html:
            sections.append(("Minimum qualifications:", min_quals_html))

        combined = _combine_sections(sections)
        if not is_placeholder_description(combined):
            return combined
    except Exception as exc:
        logger.debug("Google Careers hydration failed (%s): %s", url, exc)
    return ""


async def _hydrate_zwayam(
    client: httpx.AsyncClient,
    job: Job,
    board_token: str | None,
    headers: dict[str, str],
) -> str:
    """Fetch complete `longDescription` from Zwayam careers detail API."""
    url = (job.apply_url or "").strip()
    if "/jobview/" not in url or not board_token:
        return ""
    import base64

    cid_raw = board_token.split("|", 1)[0].strip()
    domain = board_token.split("|", 1)[1].strip() if "|" in board_token else urlparse(url).netloc
    try:
        company_id_int = int(cid_raw) if cid_raw.isdigit() else int(base64.b64decode(cid_raw).decode().strip())
    except Exception:
        return ""
    job_url_slug = url.split("/jobview/", 1)[1].split("?", 1)[0].strip("/")
    if not job_url_slug:
        return ""
    try:
        r = await client.post(
            "https://public.zwayam.com/jobs-service/v1/jobs/careersite",
            headers={
                **headers,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "Origin": f"https://{domain}",
                "Referer": f"https://{domain}/",
            },
            json={"companyId": company_id_int, "jobUrl": job_url_slug},
        )
        if r.status_code == 200:
            raw = str((r.json() or {}).get("longDescription") or "")
            cleaned = clean_html_preserving_formatting(raw)
            cleaned = re.sub(r"([A-Za-z])\?(s|t|m|d|ll|re|ve)\b", r"\1'\2", cleaned)
            if not is_placeholder_description(cleaned):
                return cleaned
    except Exception as exc:
        logger.debug("Zwayam hydration failed (%s): %s", job_url_slug, exc)
    return ""


async def _hydrate_zohorecruit(
    client: httpx.AsyncClient,
    job: Job,
    board_token: str | None,
    headers: dict[str, str],
) -> str:
    host = ""
    pagename = "Careers"
    if board_token and "|" in board_token:
        host, pagename = [p.strip() for p in board_token.split("|", 1)]
    elif board_token:
        host = board_token.strip()
    else:
        parsed = urlparse(job.apply_url or "")
        host = (parsed.netloc or "").strip()
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0].lower() == "jobs":
            pagename = parts[1]
    ext_id = (job.external_job_id or "").strip()
    if not host or not ext_id:
        return ""
    detail_url = f"https://{host}/recruit/v2/public/Job_Openings/{ext_id}?pagename={pagename}"
    try:
        r = await client.get(detail_url, headers={**headers, "Accept": "application/json"})
        if r.status_code != 200:
            return ""
        items = (r.json() or {}).get("data") or []
        if isinstance(items, list) and items and isinstance(items[0], dict):
            raw_desc = str(items[0].get("Job_Description") or "")
            cleaned = clean_html_preserving_formatting(raw_desc)
            if not is_placeholder_description(cleaned):
                return cleaned
    except Exception as exc:
        logger.debug("Zoho Recruit hydration failed (%s): %s", ext_id, exc)
    return ""


def parse_oracle_cloud_apply_url(url: str | None) -> tuple[str, str, str] | None:
    """Return (host, site_number, job_id) from an Oracle Cloud HCM job URL."""
    if not url:
        return None
    m = _ORACLE_CLOUD_JOB_URL_RE.search(url.strip())
    if not m:
        return None
    return m.group(1), m.group(2), m.group(3)


def compose_oracle_cloud_description(detail: dict[str, Any]) -> str:
    """Combine Oracle Cloud requisition detail fields cleanly without duplicate headings or text."""
    seen: set[str] = set()
    parts: list[str] = []
    for key, heading, heading_prefix_re in (
        ("ExternalDescriptionStr", None, None),
        ("ExternalResponsibilitiesStr", "Responsibilities", r"^(?:key\s+)?responsibilit"),
        ("ExternalQualificationsStr", "Qualifications", r"^(?:(?:minimum|basic|preferred|required)\s+)?qualificat"),
    ):
        cleaned = clean_html_preserving_formatting(str(detail.get(key) or ""))
        if not cleaned:
            continue
        norm = re.sub(r"\s+", " ", cleaned.lower())
        if norm in seen:
            continue
        seen.add(norm)
        if heading and heading_prefix_re and not re.match(heading_prefix_re, cleaned, re.IGNORECASE):
            parts.append(f"{heading}\n{cleaned}")
        else:
            parts.append(cleaned)
    return "\n\n".join(parts).strip()[:12000]


async def _hydrate_oracle_cloud(
    client: httpx.AsyncClient,
    job: Job,
    headers: dict[str, str],
) -> str:
    parsed = parse_oracle_cloud_apply_url(job.apply_url)
    if not parsed:
        return ""
    host, site_number, job_id = parsed
    api_url = f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
    try:
        r = await client.get(
            api_url,
            params={
                "onlyData": "true",
                "expand": "all",
                "finder": f'ById;Id="{job_id}",siteNumber={site_number}',
            },
            headers={**headers, "Accept": "application/json"},
        )
        if r.status_code != 200:
            return ""
        items = (r.json() or {}).get("items") or []
        if not items or not isinstance(items[0], dict):
            return ""
        combined = compose_oracle_cloud_description(items[0])
        if not is_placeholder_description(combined):
            return combined
    except Exception as exc:
        logger.debug("Oracle Cloud hydration failed (%s/%s/%s): %s", host, site_number, job_id, exc)
    return ""


async def _hydrate_generic_html(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
) -> str:
    if not url or not url.startswith(("http://", "https://")):
        return ""
    try:
        r = await client.get(url, headers=headers)
        if r.status_code >= 400 or not r.text:
            return ""
        if _BOT_CHALLENGE_RE.search(r.text):
            return ""

        ld_text = _extract_json_ld_job_posting(r.text)
        if ld_text:
            return ld_text

        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup.find_all(["script", "style", "noscript", "nav", "header", "footer", "aside"]):
            tag.decompose()

        for sel in (
            "[data-automation-id='jobPostingDescription']",
            "#job-detail",
            "[id*='job-description']",
            "[class*='job-description']",
            "[class*='description__text']",
            "article",
            "main",
        ):
            el = soup.select_one(sel)
            if el is None:
                continue
            cand = clean_html_preserving_formatting(str(el))
            if not is_placeholder_description(cand) and len(cand) >= 180:
                return cand[:12000]
    except Exception as exc:
        logger.debug("Generic HTML hydration failed (%s): %s", url, exc)
    return ""


async def fetch_hydrated_description_text(
    job: Job,
    company: Company | None,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = HYDRATION_TIMEOUT_SECONDS,
) -> str:
    """Resolve real job description text from structured ATS APIs or HTML fallback."""
    comp_name = (company.name if company else "").strip()
    comp_slug = (company.slug if company else "").strip().lower()
    cfg = COMPANIES_BY_SLUG.get(comp_slug)
    ats_type = (company.ats_type if company and company.ats_type else None) or (cfg.ats_type if cfg else None)
    board_token = (company.ats_slug if company and company.ats_slug else None) or (cfg.ats_board_token if cfg else None)
    apply_url = (job.apply_url or "").strip()
    headers = {
        **DEFAULT_HEADERS,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    }

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=min(2.0, timeout_seconds)),
            follow_redirects=True,
        )

    try:
        text = ""
        low_url = apply_url.lower()

        if "amazon.jobs" in low_url or comp_name.lower() == "amazon":
            text = await _hydrate_amazon(client, job, headers)
        elif "google.com/about/careers" in low_url or comp_name.lower() == "google":
            text = await _hydrate_google(client, job, headers)
        elif "greenhouse.io" in low_url or ats_type == "greenhouse":
            text = await _hydrate_greenhouse(client, job, board_token, headers)
        elif "lever.co" in low_url or ats_type == "lever":
            text = await _hydrate_lever(client, job, board_token, headers)
        elif "smartrecruiters.com" in low_url or ats_type == "smartrecruiters":
            text = await _hydrate_smartrecruiters(client, job, board_token, headers)
        elif "myworkdayjobs.com" in low_url or ats_type == "workday":
            text = await _hydrate_workday(client, job, headers)
        elif "/jobview/" in low_url or ats_type == "zwayam":
            text = await _hydrate_zwayam(client, job, board_token, headers)
        elif "hcmui/candidateexperience" in low_url or ats_type == "oracle_cloud":
            text = await _hydrate_oracle_cloud(client, job, headers)
        elif "zohorecruit" in low_url or "careers.zohocorp.com" in low_url or ats_type == "zohorecruit":
            text = await _hydrate_zohorecruit(client, job, board_token, headers)

        if (
            is_placeholder_description(text)
            and apply_url
            and "greenhouse.io" not in low_url
            and "hcmui/candidateexperience" not in low_url
        ):
            html_text = await _hydrate_generic_html(client, apply_url, headers)
            if not is_placeholder_description(html_text):
                text = html_text

        return text[:12000] if not is_placeholder_description(text) else ""
    finally:
        if owns_client:
            await client.aclose()


def apply_hydrated_description_to_job(job: Job, hydrated: str) -> bool:
    """Apply clean hydrated description, merged skills, and missing min experience to `job`."""
    if not hydrated or is_placeholder_description(hydrated):
        return False

    job.description = hydrated

    existing_skills = list(job.skills or [])
    detected = extract_skills(job.title, hydrated[:5000])
    seen_low = {s.lower() for s in existing_skills}
    for skill in detected:
        if skill.lower() not in seen_low:
            seen_low.add(skill.lower())
            existing_skills.append(skill)
    job.skills = existing_skills[:20]

    if job.experience_min_years is None:
        exp = extract_experience_range(title=job.title, description=hydrated[:4000])
        if exp.min_experience_years is not None:
            job.experience_min_years = exp.min_experience_years
            job.experience_max_years = exp.max_experience_years
            job.experience_label = exp.experience_label
    return True


async def hydrate_job_description(
    job: Job,
    db: AsyncSession,
    *,
    client: httpx.AsyncClient | None = None,
    timeout_seconds: float = HYDRATION_TIMEOUT_SECONDS,
    commit: bool = True,
) -> Job:
    """Hydrate a job's missing/placeholder description from ATS/portal and persist to DB."""
    if not is_truncated_teaser_description(job):
        return job

    company = await db.get(Company, job.company_id)
    try:
        hydrated = await asyncio.wait_for(
            fetch_hydrated_description_text(
                job,
                company,
                client=client,
                timeout_seconds=timeout_seconds,
            ),
            timeout=timeout_seconds,
        )
    except asyncio.TimeoutError:
        logger.debug("Hydration timed out after %.1fs for job %s", timeout_seconds, job.id)
        return job
    if not apply_hydrated_description_to_job(job, hydrated):
        return job

    clear_hydration_cooldown(job.id)
    if commit:
        await db.commit()
        await db.refresh(job)
    return job
