from __future__ import annotations

import asyncio
import base64
import json
import re
from urllib.parse import urlparse

import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseJobFetcher
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
)
from app.schemas.job import RawJobPosting
from app.services.job_description_hydrator import clean_html_preserving_formatting

_MOJIBAKE_APOS_RE = re.compile(r"([A-Za-z])\?(s|t|m|d|ll|re|ve)\b")


def _clean_zwayam_text(raw: str | None) -> str:
    cleaned = clean_html_preserving_formatting(raw)
    if not cleaned:
        return ""
    return _MOJIBAKE_APOS_RE.sub(r"\1'\2", cleaned)


def decode_zwayam_company_id(company_id_b64: str) -> int | None:
    raw = (company_id_b64 or "").strip()
    if raw.isdigit():
        return int(raw)
    try:
        decoded = base64.b64decode(raw).decode("utf-8").strip()
        if decoded.isdigit():
            return int(decoded)
    except Exception:
        pass
    return None


class ZwayamATSAdapter(BaseJobFetcher):
    """Universal Zwayam careers API adapter (`https://public.zwayam.com/`).

    Expects `ats_board_token` in `<company_id_b64>|<careers_domain>` format,
    e.g. `MTYzNDQ=|careers.persistent.com`.
    """

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        token = str(
            config.ats_board_token or config.ats_config.get("board_token") or ""
        ).strip()
        if "|" in token:
            self.company_id_b64, self.domain = [p.strip() for p in token.split("|", 1)]
        else:
            self.company_id_b64 = token
            self.domain = urlparse(config.careers_url or "").netloc.strip()
        self.company_id_int = decode_zwayam_company_id(self.company_id_b64)

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 250,
    ) -> tuple[list[RawJobPosting], int | None]:
        if not self.company_id_b64 or not self.domain:
            raise ValueError(
                f"Invalid Zwayam token for {self.company_name}. "
                "Expected '<company_id_b64>|<careers_domain>'."
            )

        effective_limit = limit if limit > 0 else 600
        max_pages = max(1, (effective_limit + 8) // 9)
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "application/json",
            "Origin": f"https://{self.domain}",
            "Referer": f"https://{self.domain}/",
        }

        raw_sources: list[dict] = []
        seen_ids: set[str] = set()
        offset = 0
        india_total: int | None = None

        for _ in range(max_pages):
            filter_cri = {
                "paginationStartNo": offset,
                "selectedCall": "facet",
                "sortCriteria": {"name": "modifiedDate", "isAscending": False},
                "anyOfTheseWords": "",
                "facetSelectionString": {"Location": ["India"]},
            }
            form = {
                "filterCri": (None, json.dumps(filter_cri)),
                "domain": (None, self.domain),
                "companyId": (None, self.company_id_b64),
            }
            resp = await request_with_retry(
                client,
                "POST",
                "https://public.zwayam.com/jobs/search",
                headers=headers,
                files=form,
                max_retries=1,
            )
            inner = (resp.json() or {}).get("data") or {}
            if india_total is None and inner.get("totalCount") is not None:
                india_total = int(inner["totalCount"])
            batch = inner.get("data") or []
            if not batch:
                break

            for entry in batch:
                src = entry.get("_source") or {}
                title = str(src.get("jobTitle") or "").strip()
                ext_id = str(src.get("jobCode") or src.get("id") or "").strip()
                if not title or not ext_id or ext_id in seen_ids:
                    continue
                seen_ids.add(ext_id)
                raw_sources.append(src)
                if len(raw_sources) >= effective_limit:
                    break

            offset += len(batch)
            if len(raw_sources) >= effective_limit or not inner.get("hasMoreData"):
                break

        sem = asyncio.Semaphore(1)

        async def _build_posting(src: dict) -> RawJobPosting:
            title = str(src.get("jobTitle") or "").strip()
            ext_id = str(src.get("jobCode") or src.get("id") or "").strip()
            raw_loc = str(src.get("location") or "India").strip() or "India"
            job_url_slug = str(src.get("jobUrl") or "").strip()

            full_desc = ""
            if self.company_id_int and job_url_slug and len(raw_sources) <= 25:
                async with sem:
                    await asyncio.sleep(0.35)
                    try:
                        rd = await request_with_retry(
                            client,
                            "POST",
                            "https://public.zwayam.com/jobs-service/v1/jobs/careersite",
                            headers={**headers, "Content-Type": "application/json"},
                            json={"companyId": self.company_id_int, "jobUrl": job_url_slug},
                            max_retries=0,
                        )
                        detail = rd.json() or {}
                        full_desc = _clean_zwayam_text(
                            str(detail.get("longDescription") or "")
                        )
                    except Exception:
                        full_desc = ""

            if not full_desc:
                raw_desc = (
                    src.get("mediumDescription")
                    or src.get("shortDescription")
                    or src.get("mediumDescriptionWithoutHtml")
                    or ""
                )
                full_desc = _clean_zwayam_text(str(raw_desc))

            min_e = str(src.get("minYrsOfExperience") or "").strip()
            max_e = str(src.get("maxYrsOfExperience") or "").strip()
            raw_exp = None
            if min_e and max_e:
                raw_exp = f"{min_e}-{max_e} yrs"
            elif min_e:
                raw_exp = f"{min_e}+ yrs"

            skills_hint: list[str] = []
            for key in ("mandatorySkills", "desiredSkillList"):
                vals = src.get(key)
                if isinstance(vals, list):
                    for s in vals:
                        s_str = str(s).strip()
                        if s_str and s_str not in skills_hint:
                            skills_hint.append(s_str)

            apply_url = (
                f"https://{self.domain}/jobview/{job_url_slug}"
                if job_url_slug
                else f"https://{self.domain}/"
            )
            posted_at = parse_date_to_iso(src.get("modifiedDate") or src.get("createdDate"))
            work_mode = str(src.get("workMode") or "").strip() or None

            return RawJobPosting(
                external_job_id=ext_id,
                company_name=self.company_name,
                title=title,
                description=full_desc[:12000] if full_desc else None,
                locations=[raw_loc],
                workplace_type=normalize_workplace_type(
                    work_mode, title, raw_loc, full_desc[:400]
                ),
                raw_experience_text=raw_exp,
                skills_hint=skills_hint[:10],
                apply_url=apply_url,
                posted_at=posted_at,
            )

        jobs = list(await asyncio.gather(*(_build_posting(s) for s in raw_sources)))
        self._last_portal_fetched_count = india_total if india_total is not None else len(jobs)
        return jobs, india_total
