import json

import httpx
from bs4 import BeautifulSoup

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


class AtlassianFetcher(BaseCompanyFetcher):
    """Fetcher for Atlassian's public careers listings JSON endpoint."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.endpoint = str(
            config.ats_config.get("endpoint")
            or "https://www.atlassian.com/endpoint/careers/listings"
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        response = await request_with_retry(
            client,
            "GET",
            self.endpoint,
            headers=DEFAULT_HEADERS,
        )
        raw_jobs = response.json()
        if not isinstance(raw_jobs, list):
            return [], 0

        jobs: list[NormalizedJob] = []
        india_total = 0

        for item in raw_jobs:
            title = str(item.get("title") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue

            raw_locs = [str(l).strip() for l in (item.get("locations") or []) if l]
            if not any(is_india_location(l) for l in raw_locs):
                continue

            india_total += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            locs = normalize_india_locations(raw_locs, filter_to_india=True)
            desc = " ".join(
                strip_html(item.get(k))
                for k in ("overview", "responsibilities", "qualifications")
                if item.get(k)
            )
            category = str(item.get("category") or "")
            portal_post = item.get("portalJobPost") or {}
            apply_url = str(
                portal_post.get("url")
                or f"https://www.atlassian.com/company/careers/details/{ext_id}"
            ).strip()
            workplace = normalize_workplace_type(
                item.get("type"),
                title,
                " ".join(raw_locs),
                desc[:400],
            )
            exp_range = extract_experience_range(title, desc[:2500])
            skills = extract_skills(title, category, desc[:2500])
            posted_at = parse_date_to_iso(portal_post.get("updatedDate"))

            jobs.append(
                NormalizedJob(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=desc[:12000] if desc else None,
                    locations=locs or ["India"],
                    workplace_type=workplace,
                    experience_range=exp_range,
                    skills=skills,
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )

        return jobs, india_total


class PhonePeFetcher(BaseCompanyFetcher):
    """Fetcher for PhonePe's public Apollo job-postings JSON feed."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.endpoint = str(
            config.ats_config.get("endpoint")
            or "https://www.phonepe.com/apollo/job-postings/latest.json"
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        response = await request_with_retry(
            client,
            "GET",
            self.endpoint,
            headers=DEFAULT_HEADERS,
        )
        data = response.json()
        results = data.get("results") or []

        jobs: list[NormalizedJob] = []
        published_total = 0

        for item in results:
            if str(item.get("status") or "").upper() != "PUBLIC":
                continue
            apply_url = str(item.get("applyUrl") or "").strip()
            title = str(item.get("title") or "").strip()
            if not apply_url or not title:
                continue

            published_total += 1
            if limit > 0 and len(jobs) >= limit:
                continue

            ext_id = apply_url.rstrip("/").rsplit("/", 1)[-1].split("-")[0] or f"pp-{published_total}"
            raw_loc = str(item.get("location") or "India").strip()
            dept = str(item.get("department") or "").strip()
            locs = normalize_india_locations([f"{raw_loc}, India" if "india" not in raw_loc.lower() else raw_loc], filter_to_india=False)
            workplace = normalize_workplace_type(item.get("type"), title, raw_loc)
            exp_range = extract_experience_range(title)
            skills = extract_skills(title, dept)
            posted_at = parse_date_to_iso(item.get("updatedAt"))

            jobs.append(
                NormalizedJob(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    locations=locs or [raw_loc],
                    workplace_type=workplace,
                    experience_range=exp_range,
                    skills=skills,
                    apply_url=apply_url,
                    posted_at=posted_at,
                )
            )

        return jobs, published_total


class GoldmanSachsFetcher(BaseCompanyFetcher):
    """Fetcher for Goldman Sachs Careers GraphQL endpoint."""

    _QUERY = """
    query GetRoles($searchQueryInput: RoleSearchQueryInput!) {
      roleSearch(searchQueryInput: $searchQueryInput) {
        totalCount
        items {
          roleId
          jobTitle
          locations {
            country
            city
            state
          }
          jobFunction
          corporateTitle
        }
      }
    }
    """

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.graphql_url = str(
            config.ats_config.get("graphql_url")
            or "https://api-higher.gs.com/gateway/api/v1/graphql"
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        headers = {
            **DEFAULT_HEADERS,
            "Content-Type": "application/json",
            "Origin": "https://higher.gs.com",
            "Referer": "https://higher.gs.com/",
        }

        jobs: list[NormalizedJob] = []
        total_count: int | None = None
        page_num = 0
        page_size = 50 if (limit == 0 or limit > 50) else limit

        while True:
            payload = {
                "query": self._QUERY,
                "variables": {
                    "searchQueryInput": {
                        "page": {"pageSize": page_size, "pageNumber": page_num},
                        "experiences": ["PROFESSIONAL"],
                        "filters": [
                            {"filterCategoryType": "LOCATION", "filters": [{"filter": "India"}]}
                        ],
                    }
                },
            }
            response = await request_with_retry(
                client,
                "POST",
                self.graphql_url,
                headers=headers,
                json=payload,
            )
            data = response.json()
            role_search = (data.get("data") or {}).get("roleSearch") or {}
            if total_count is None and role_search.get("totalCount") is not None:
                total_count = int(role_search["totalCount"])

            items = role_search.get("items") or []
            if not items:
                break

            for item in items:
                title = str(item.get("jobTitle") or "").strip()
                role_id = str(item.get("roleId") or "").strip()
                if not title or not role_id:
                    continue

                raw_locs: list[str] = []
                for loc in item.get("locations") or []:
                    city = str(loc.get("city") or "").strip()
                    country = str(loc.get("country") or "").strip()
                    if city or country:
                        raw_locs.append(", ".join(p for p in [city, country] if p))

                locs = normalize_india_locations(raw_locs, filter_to_india=True)
                job_fn = str(item.get("jobFunction") or "")
                corp_title = str(item.get("corporateTitle") or "")
                skills = extract_skills(title, job_fn, corp_title)
                exp_range = extract_experience_range(title, corp_title)
                workplace = normalize_workplace_type(None, title, " ".join(raw_locs))

                jobs.append(
                    NormalizedJob(
                        external_job_id=role_id,
                        company_name=self.company_name,
                        title=title,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=exp_range,
                        skills=skills,
                        apply_url=f"https://higher.gs.com/roles/{role_id}",
                        posted_at=None,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_count

            page_num += 1
            if total_count is not None and page_num * page_size >= total_count:
                break
            if len(items) < page_size:
                break

        return jobs, total_count


class IntuitFetcher(BaseCompanyFetcher):
    """Fetcher for Intuit's Radancy / TalentBrew search-jobs AJAX endpoint."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.base_url = str(config.ats_config.get("base_url") or "https://jobs.intuit.com").rstrip("/")

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        url = f"{self.base_url}/search-jobs/results"
        headers = {**DEFAULT_HEADERS, "X-Requested-With": "XMLHttpRequest"}

        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        page = 1
        page_size = 50 if (limit == 0 or limit > 50) else limit

        while True:
            params = {
                "ActiveFacetID": "1269750",
                "CurrentPage": str(page),
                "RecordsPerPage": str(page_size),
                "SearchResultsModuleName": "Search Results",
                "FacetType": "0",
                "SearchType": "5",
                "Keywords": "India",
            }
            response = await request_with_retry(
                client,
                "GET",
                url,
                headers=headers,
                params=params,
            )
            payload = response.json()
            results_html = payload.get("results") or ""
            if not results_html:
                break

            soup = BeautifulSoup(results_html, "html.parser")
            if total_available is None:
                section = soup.select_one("section#search-results")
                if section and section.get("data-total-results"):
                    try:
                        total_available = int(str(section["data-total-results"]))
                    except ValueError:
                        pass

            cards = soup.select("section#search-results-list li") or soup.select("li a[data-job-id]")
            if not cards:
                break

            added_in_page = 0
            for card in cards:
                link = card if card.name == "a" else card.select_one("a[data-job-id]")
                if not link:
                    continue
                ext_id = str(link.get("data-job-id") or "").strip()
                href = str(link.get("href") or "").strip()
                title_el = link.select_one("h2") or link.select_one(".job-title") or link
                title = title_el.get_text(strip=True)
                if not ext_id or not title:
                    continue

                loc_el = card.select_one(".job-location") if card.name != "a" else None
                raw_loc = loc_el.get_text(" ", strip=True) if loc_el else "India"
                if raw_loc and not is_india_location(raw_loc):
                    continue

                date_el = card.select_one(".job-date-posted") if card.name != "a" else None
                posted_at = parse_date_to_iso(date_el.get_text(strip=True) if date_el else None)
                apply_url = f"{self.base_url}{href}" if href.startswith("/") else (href or self.config.career_portal_url)
                locs = normalize_india_locations([raw_loc], filter_to_india=True)
                workplace = normalize_workplace_type(None, title, raw_loc)
                exp_range = extract_experience_range(title)
                skills = extract_skills(title)

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=exp_range,
                        skills=skills,
                        apply_url=apply_url,
                        posted_at=posted_at,
                    )
                )
                added_in_page += 1
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_available

            if added_in_page == 0 or len(cards) < page_size:
                break
            page += 1

        return jobs, total_available


class UberFetcher(BaseCompanyFetcher):
    """Fetcher for Uber Careers JSON RPC endpoint (reports WAF blocks cleanly if active)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.endpoint = str(
            config.ats_config.get("endpoint")
            or "https://jobs.uber.com/api/loadSearchJobsResults?localeCode=en"
        )

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        headers = {
            **DEFAULT_HEADERS,
            "Content-Type": "application/json",
            "x-csrf-token": "x",
            "Origin": "https://jobs.uber.com",
            "Referer": "https://jobs.uber.com/en/search/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        }
        response = await request_with_retry(
            client,
            "POST",
            self.endpoint,
            headers=headers,
            json={
                "params": {"location": [{"country": "IND"}]},
                "limit": limit or 250,
                "page": 0,
            },
        )
        data = response.json()
        raw_jobs = ((data.get("data") or {}).get("results")) or []
        jobs: list[NormalizedJob] = []
        for item in raw_jobs:
            title = str(item.get("title") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            if not title or not ext_id:
                continue
            loc = item.get("location") or {}
            raw_loc = ", ".join(p for p in [str(loc.get("city") or ""), str(loc.get("countryName") or "India")] if p)
            locs = normalize_india_locations([raw_loc], filter_to_india=True)
            jobs.append(
                NormalizedJob(
                    external_job_id=ext_id,
                    company_name=self.company_name,
                    title=title,
                    description=strip_html(str(item.get("description") or ""))[:12000] or None,
                    locations=locs or ["India"],
                    workplace_type=normalize_workplace_type(None, title, raw_loc),
                    experience_range=extract_experience_range(title, str(item.get("description") or "")),
                    skills=extract_skills(title, str(item.get("department") or "")),
                    apply_url=f"https://www.uber.com/global/en/careers/list/{ext_id}/",
                    posted_at=parse_date_to_iso(item.get("creationDate")),
                )
            )
        return jobs, len(jobs)


class TurboHireAdapter(BaseCompanyFetcher):
    """Reusable fetcher for TurboHire career portal JSON APIs (Flipkart, Purplle, Pine Labs, Setu)."""

    def __init__(self, config: CompanyConfig) -> None:
        self.config = config
        self.company_name = config.name
        self.career_page_id = str(
            config.ats_config.get("career_page_id")
            or "4d757ba0-3d57-448a-b82c-238ed87ac90f"
        )
        self.portal_base_url = str(
            config.ats_config.get("base_url") or "https://flipkart.turbohire.co"
        ).rstrip("/")

    @staticmethod
    def _parse_locations(raw_loc: object) -> list[str]:
        if isinstance(raw_loc, str) and raw_loc.strip().startswith("["):
            try:
                parsed = json.loads(raw_loc)
                addrs = [
                    str(entry.get("Address") or "").strip()
                    for entry in parsed
                    if isinstance(entry, dict) and entry.get("Address")
                ]
                if addrs:
                    return addrs
            except ValueError:
                pass
        if isinstance(raw_loc, str) and raw_loc.strip():
            return [raw_loc.strip()]
        return ["Bengaluru, India"]

    async def fetch_jobs(
        self,
        client: httpx.AsyncClient,
        limit: int = 25,
    ) -> tuple[list[NormalizedJob], int | None]:
        referer = f"{self.portal_base_url}/careerpage/{self.career_page_id}"
        auth_headers = {
            **DEFAULT_HEADERS,
            "Origin": self.portal_base_url,
            "Referer": referer,
        }
        tok_resp = await request_with_retry(
            client,
            "GET",
            "https://thapi.azurewebsites.net/api/token/noauth",
            headers=auth_headers,
        )
        tok_data = tok_resp.json()
        token = tok_data["access_token"] if isinstance(tok_data, dict) else str(tok_data)

        headers = {
            **auth_headers,
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        jobs: list[NormalizedJob] = []
        total_available: int | None = None
        page = 1
        page_size = 100

        while True:
            resp = await request_with_retry(
                client,
                "POST",
                f"https://thapi.azurewebsites.net/api/careerpagev2/filteredjobs?orgId={self.career_page_id}&pageType=0",
                headers=headers,
                json={
                    "Filters": {},
                    "SearchText": "",
                    "PageNumber": page,
                    "PageSize": page_size,
                },
            )
            payload = resp.json()
            if total_available is None and payload.get("Total") is not None:
                total_available = int(payload["Total"])

            items = payload.get("Result") or []
            if not items:
                break

            for item in items:
                title = str(item.get("JobTitle") or item.get("Title") or "").strip()
                ext_id = str(item.get("JobCode") or item.get("JobId") or "").strip()
                obf_id = str(item.get("JobIdObfuscated") or item.get("JobId") or ext_id).strip()
                if not title or not ext_id:
                    continue

                raw_locs = self._parse_locations(item.get("Location"))
                locs = normalize_india_locations(raw_locs, filter_to_india=True)
                dept = str(item.get("Department") or "").strip()
                workplace = normalize_workplace_type(
                    str(item.get("Type") or ""),
                    title,
                    " ".join(raw_locs),
                )
                exp_range = extract_experience_range(title, dept)
                skills = extract_skills(title, dept)
                posted_at = parse_date_to_iso(
                    item.get("PublishedDate") or item.get("UpdatedDate")
                )

                jobs.append(
                    NormalizedJob(
                        external_job_id=ext_id,
                        company_name=self.company_name,
                        title=title,
                        locations=locs or ["India"],
                        workplace_type=workplace,
                        experience_range=exp_range,
                        skills=skills,
                        apply_url=f"{self.portal_base_url}/job/publicjobs/{obf_id}",
                        posted_at=posted_at,
                    )
                )
                if limit > 0 and len(jobs) >= limit:
                    return jobs, total_available

            if total_available is not None and page * page_size >= total_available:
                break
            if len(items) < page_size:
                break
            page += 1

        return jobs, total_available


FlipkartFetcher = TurboHireAdapter
