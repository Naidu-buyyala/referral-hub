from __future__ import annotations

import json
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


class ZwayamATSAdapter(BaseJobFetcher):
    """Universal Zwayam careers API adapter (`https://public.zwayam.com/jobs/search`).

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

        jobs: list[RawJobPosting] = []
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

                raw_loc = str(src.get("location") or "India").strip() or "India"
                min_e = str(src.get("minYrsOfExperience") or "").strip()
                max_e = str(src.get("maxYrsOfExperience") or "").strip()
                raw_exp = None
                if min_e and max_e:
                    raw_exp = f"{min_e}-{max_e} yrs"
                elif min_e:
                    raw_exp = f"{min_e}+ yrs"

                raw_desc = (
                    src.get("mediumDescription")
                    or src.get("shortDescription")
                    or src.get("mediumDescriptionWithoutHtml")
                    or ""
                )
                desc_clean = clean_html_preserving_formatting(str(raw_desc))

                skills_hint: list[str] = []
                for key in ("mandatorySkills", "desiredSkillList"):
                    vals = src.get(key)
                    if isinstance(vals, list):
                        for s in vals:
                            s_str = str(s).strip()
                            if s_str and s_str not in skills_hint:
                                skills_hint.append(s_str)

                job_url_slug = str(src.get("jobUrl") or "").strip()
                apply_url = (
                    f"https://{self.domain}/jobview/{job_url_slug}"
                    if job_url_slug
                    else f"https://{self.domain}/"
                )
                posted_at = parse_date_to_iso(src.get("modifiedDate") or src.get("createdDate"))
                work_mode = str(src.get("workMode") or "").strip() or None

                jobs.append(
                    RawJobPosting(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        description=desc_clean[:12000] if desc_clean else None,
                        locations=[raw_loc],
                        workplace_type=normalize_workplace_type(
                            work_mode, title, raw_loc, desc_clean[:400]
                        ),
                        raw_experience_text=raw_exp,
                        skills_hint=skills_hint[:10],
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if len(jobs) >= effective_limit:
                    break

            offset += len(batch)
            if len(jobs) >= effective_limit or not inner.get("hasMoreData"):
                break

        self._last_portal_fetched_count = india_total if india_total is not None else len(jobs)
        return jobs, india_total
