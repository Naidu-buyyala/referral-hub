import httpx

from app.config.companies_registry import CompanyConfig
from app.fetchers.base import BaseCompanyFetcher
from app.fetchers.utils import (
    DEFAULT_HEADERS,
    extract_experience_range,
    extract_skills,
    is_india_location,
    normalize_india_locations,
    normalize_workplace_type,
    parse_date_to_iso,
    request_with_retry,
    strip_html,
)
from app.schemas.job import NormalizedJob


class PhenomAdapter(BaseCompanyFetcher):
    """Reusable adapter for Phenom People /widgets career portals (Adobe, Cisco, Mastercard)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.base_url = str(config.ats_config["base_url"]).rstrip("/")
        self.country_filter = str(config.ats_config.get("country_filter") or "India")
        self.apply_base_url = str(config.ats_config.get("apply_base_url") or f"{self.base_url}/us/en/job").rstrip("/")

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
                exp_range = extract_experience_range(title, desc[:2000])
                posted_at = parse_date_to_iso(item.get("postedDate") or item.get("dateCreated"))
                apply_url = str(item.get("applyUrl") or f"{self.apply_base_url}/{ext_id}").strip()

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        description=desc[:12000] if desc else None,
                        locations=locs,
                        workplace_type=workplace,
                        experience_range=exp_range,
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

        return jobs, total_hits
