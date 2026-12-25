import asyncio
import json
import re
import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.experience_parser import extract_experience_range as parse_experience_range
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_skills,
    is_india_location,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob

_JSON_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)


class PhenomAdapter(BaseCompanyFetcher):
    """Reusable adapter for Phenom People /widgets career portals (Adobe, Cisco, Mastercard)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.base_url = str(config.ats_config["base_url"]).rstrip("/")
        self.country_filter = str(config.ats_config.get("country_filter") or "India")
        self.explicit_apply_base = str(config.ats_config.get("apply_base_url") or "").rstrip("/")
        self.apply_base_url = self.explicit_apply_base or f"{self.base_url}/us/en/job"

    async def _resolve_apply_base_url(
        self,
        client: httpx.AsyncClient,
        sample_ext_id: str,
    ) -> str | None:
        """Verify the portal's true job locale prefix so apply_url lands on the exact job (never a 303 homepage redirect)."""
        if self.explicit_apply_base:
            return self.explicit_apply_base

        # Prefer locale hint encoded in Phenom jobSeqNo before probing alternates.
        candidates: list[str] = []
        upper_id = sample_ext_id.upper()
        if upper_id.endswith("EXTERNALENIN"):
            candidates.append(f"{self.base_url}/in/en/job")
        elif upper_id.endswith("EXTERNALENGLOBAL"):
            candidates.append(f"{self.base_url}/global/en/job")
        for fallback in (
            f"{self.base_url}/global/en/job",
            f"{self.base_url}/in/en/job",
            f"{self.base_url}/us/en/job",
        ):
            if fallback not in candidates:
                candidates.append(fallback)

        probe_headers = {**DEFAULT_HEADERS}
        for base in candidates:
            try:
                resp = await client.get(
                    f"{base}/{sample_ext_id}",
                    headers=probe_headers,
                    follow_redirects=False,
                    timeout=6.0,
                )
                if resp.status_code == 200:
                    return base
                loc = str(resp.headers.get("location") or "")
                if resp.status_code in (301, 302, 303, 307, 308) and "/job/" in loc:
                    return base
            except Exception:
                continue
        return None

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"{self.base_url}/widgets"
        headers = {
            **DEFAULT_HEADERS,
            "Content-Type": "application/json",
            "Referer": f"{self.base_url}/us/en/search-results",
            "Origin": self.base_url,
        }

        jobs: list[NormalizedJob] = []
        total_hits: int | None = None
        offset = 0
        page_size = 50 if (limit == 0 or limit > 50) else limit

        resolved_apply_base: str | None = self.explicit_apply_base or None
        apply_base_checked = bool(self.explicit_apply_base)

        while True:
            payload = {
                "lang": "en_us",
                "deviceType": "desktop",
                "country": "us",
                "pageName": "search-results",
                "ddoKey": "refineSearch",
                "sortBy": "",
                "subsearch": "",
                "from": offset,
                "jobs": True,
                "counts": offset == 0,
                "all_fields": ["country", "city", "state", "category"],
                "size": page_size,
                "clearAll": False,
                "jdsource": "facets",
                "isSliderEnable": False,
                "selected_fields": {"country": [self.country_filter]},
            }
            response = await request_with_retry(
                client,
                "POST",
                url,
                headers=headers,
                json=payload,
            )
            data = response.json()
            refine = data.get("refineSearch") or {}
            if total_hits is None and refine.get("totalHits") is not None:
                total_hits = int(refine["totalHits"])

            raw_jobs = (refine.get("data") or {}).get("jobs") or []
            if not raw_jobs:
                break

            for item in raw_jobs:
                title = str(item.get("title") or "").strip()
                ext_id = str(item.get("jobSeqNo") or item.get("reqId") or item.get("jobId") or "").strip()
                if not title or not ext_id:
                    continue

                raw_locs: list[str] = []
                for key in ("cityStateCountry", "location", "cityState"):
                    val = item.get(key)
                    if isinstance(val, str) and val.strip():
                        raw_locs.append(val.strip())
                multi_locs = item.get("multi_location") or []
                if isinstance(multi_locs, list):
                    raw_locs.extend(str(m).strip() for m in multi_locs if m)

                locs = normalize_india_locations(raw_locs, filter_to_india=True)
                if not locs:
                    # Fallback if country facet matched India even when city string is sparse
                    locs = [str(item.get("city") or "India")]
                elif raw_locs and not any(is_india_location(l) for l in raw_locs):
                    locs = ["India"]

                desc = strip_html(item.get("descriptionTeaser") or item.get("description"))
                ml_skills = [str(s).strip() for s in (item.get("ml_skills") or []) if s]
                category = str(item.get("category") or "")
                extracted = extract_skills(title, category, desc[:1500], " ".join(ml_skills))
                merged_skills = list(dict.fromkeys([*extracted, *[s.title() for s in ml_skills[:5]]]))[:8]

                workplace = normalize_workplace_type(item.get("workLocation"), title, desc[:400], " ".join(raw_locs))
                exp_parsed = parse_experience_range(title=title, description=desc[:2000])
                posted_at = parse_date_to_iso(item.get("postedDate") or item.get("dateCreated"))
                explicit_item_url = str(item.get("applyUrl") or "").strip()
                if not explicit_item_url:
                    if not apply_base_checked:
                        resolved_apply_base = await self._resolve_apply_base_url(client, ext_id)
                        apply_base_checked = True
                    if not resolved_apply_base:
                        # Trust rule: never store a guessed Phenom URL that redirects to a homepage!
                        continue
                    apply_url = f"{resolved_apply_base}/{ext_id}"
                else:
                    apply_url = explicit_item_url

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        description=desc[:12000] if desc else None,
                        locations=locs,
                        workplace_type=workplace,
                        experience_range=exp_parsed.experience_label,
                        experience_min_years=exp_parsed.min_experience_years,
                        experience_max_years=exp_parsed.max_experience_years,
                        experience_label=exp_parsed.experience_label,
                        seniority_level=exp_parsed.seniority_level,
                        skills=merged_skills,
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_hits

            offset += len(raw_jobs)
            if total_hits is not None and offset >= total_hits:
                break
            if len(raw_jobs) < page_size:
                break

        # Hydrate Phenom's 2-line descriptionTeaser from the official JSON-LD JobPosting
        # so full qualifications, skills, and exact years of experience are always captured!
        await self._hydrate_teaser_jobs(client, jobs)
        return jobs, total_hits

    async def _hydrate_teaser_jobs(
        self,
        client: httpx.AsyncClient,
        jobs: list[NormalizedJob],
    ) -> None:
        targets = [j for j in jobs if len(j.description or "") < 600 and j.apply_url]
        if not targets:
            return
        from app.services.job_description_hydrator import clean_html_preserving_formatting

        sem = asyncio.Semaphore(5)

        async def _hydrate_one(job: NormalizedJob) -> None:
            async with sem:
                try:
                    resp = await client.get(
                        job.apply_url,
                        headers={**DEFAULT_HEADERS},
                        follow_redirects=False,
                        timeout=8.0,
                    )
                    if resp.status_code != 200:
                        return
                    for block in _JSON_LD_RE.findall(resp.text):
                        if "JobPosting" not in block:
                            continue
                        try:
                            data = json.loads(block)
                        except Exception:
                            continue
                        raw_desc = str(data.get("description") or "")
                        if not raw_desc:
                            continue
                        full_desc = clean_html_preserving_formatting(raw_desc)
                        if len(full_desc) > len(job.description or ""):
                            job.description = full_desc[:12000]
                            exp_res = parse_experience_range(title=job.title, description=full_desc)
                            if exp_res.experience_label:
                                job.experience_range = exp_res.experience_label
                                job.experience_min_years = exp_res.min_experience_years
                                job.experience_max_years = exp_res.max_experience_years
                                job.experience_label = exp_res.experience_label
                            if exp_res.seniority_level:
                                job.seniority_level = exp_res.seniority_level
                            extracted = extract_skills(job.title, full_desc[:3000])
                            if extracted:
                                job.skills = list(dict.fromkeys([*extracted, *(job.skills or [])]))[:10]
                        break
                except Exception:
                    pass

        await asyncio.gather(*(_hydrate_one(j) for j in targets))
