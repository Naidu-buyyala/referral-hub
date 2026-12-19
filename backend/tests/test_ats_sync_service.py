"""Tests for Config-Driven Free ATS Sync System (URL auto-detect, adapters, upsert/close)."""
from __future__ import annotations

import json
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.admin import (
    AdminAddAndSyncRequest,
    add_and_sync_company,
    router as admin_router,
    sync_single_company,
)
from app.db.models import Company, Job
from app.db.session import AsyncSessionLocal, engine
from app.fetchers.amazon import AmazonFetcher
from app.fetchers.location_filter import is_india_location
from app.services.ats_sync_service import (
    CompanySyncResult,
    detect_ats_from_url,
    sync_company_jobs,
)


class ATSSyncServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_url_auto_detection_all_platforms(self) -> None:
        self.assertEqual(
            detect_ats_from_url("https://boards.greenhouse.io/razorpay"),
            ("greenhouse", "razorpay"),
        )
        self.assertEqual(
            detect_ats_from_url("https://jobs.lever.co/cred"),
            ("lever", "cred"),
        )
        self.assertEqual(
            detect_ats_from_url("https://jobs.smartrecruiters.com/Visa"),
            ("smartrecruiters", "Visa"),
        )
        self.assertEqual(
            detect_ats_from_url("https://jobs.ashbyhq.com/linear"),
            ("ashby", "linear"),
        )
        self.assertEqual(
            detect_ats_from_url("https://cisco.wd5.myworkdayjobs.com/en-US/Cisco_Careers"),
            ("workday", "cisco/Cisco_Careers"),
        )
        self.assertEqual(
            detect_ats_from_url("https://www.amazon.jobs/en/search?country=IND"),
            ("amazon", "amazon"),
        )
        self.assertEqual(
            detect_ats_from_url("https://careers.example.com/open-roles"),
            ("manual", ""),
        )
        self.assertEqual(
            detect_ats_from_url(
                "https://careers.example.com/jobs",
                ats_type_override="greenhouse",
                ats_slug_override="example-co",
            ),
            ("greenhouse", "example-co"),
        )

    def test_amazon_fetcher_normalize_job_regression(self) -> None:
        job = AmazonFetcher()._normalize_job(
            {
                "id_icims": "123456",
                "title": "Software Dev Engineer II",
                "locations": ['{"normalizedLocation": "Bengaluru, India"}'],
                "description": "<p>Build distributed systems in Python and Java.</p>",
                "basic_qualifications": "<ul><li>3+ years of software development experience</li></ul>",
                "preferred_qualifications": "<ul><li>AWS experience</li></ul>",
                "job_path": "/en/jobs/123456/sde-ii",
                "posted_date": "December 18, 2026",
            }
        )
        self.assertIsNotNone(job)
        assert job is not None
        self.assertEqual(job.external_job_id, "123456")
        self.assertIn("Python", job.skills)

    def test_india_location_matcher_tokens_and_false_positives(self) -> None:
        for loc in (
            "Bengaluru, Karnataka",
            "Bangalore",
            "Cochin, Kerala",
            "Delhi NCR",
            "IN-KA-Bengaluru",
            "IN - Hyderabad",
            "Trivandrum, India",
            "Pune, Maharashtra",
            "Gurugram, Haryana",
            "Noida, Uttar Pradesh",
        ):
            self.assertTrue(is_india_location(loc), msg=f"Expected India match for {loc}")

        for non_in in ("Indianapolis, IN", "San Francisco, CA", "London, UK"):
            self.assertFalse(is_india_location(non_in), msg=f"Expected non-India for {non_in}")

    async def test_diagnostics_date_keep_null_and_http_error_reporting(self) -> None:
        comp_id = uuid.uuid4()
        slug = f"diag-{uuid.uuid4().hex[:8]}"
        old_iso = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"DiagCo-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://boards.greenhouse.io/badslug",
                    ats_type="greenhouse",
                    ats_slug="badslug",
                    active_jobs_count=0,
                    is_active=True,
                )
                db.add(comp)
                await db.commit()
                await db.refresh(comp)

                # 1. Missing/null posted_at kept; >60d excluded; real funnel message persisted
                def mixed_handler(_req: httpx.Request) -> httpx.Response:
                    return httpx.Response(
                        200,
                        json={
                            "jobs": [
                                {
                                    "id": "no-date-1",
                                    "title": "Backend Engineer",
                                    "location": {"name": "IN - Bengaluru"},
                                    "absolute_url": "https://boards.greenhouse.io/badslug/jobs/1",
                                    "updated_at": None,
                                    "content": "<p>4+ years Python experience.</p>",
                                },
                                {
                                    "id": "stale-2",
                                    "title": "Old Role",
                                    "location": {"name": "Mumbai, India"},
                                    "absolute_url": "https://boards.greenhouse.io/badslug/jobs/2",
                                    "updated_at": old_iso,
                                    "content": "<p>2+ years experience.</p>",
                                },
                                {
                                    "id": "us-3",
                                    "title": "US Sales",
                                    "location": {"name": "New York, NY"},
                                    "absolute_url": "https://boards.greenhouse.io/badslug/jobs/3",
                                    "updated_at": None,
                                    "content": "<p>US role.</p>",
                                },
                            ]
                        },
                    )

                async with httpx.AsyncClient(transport=httpx.MockTransport(mixed_handler)) as c1:
                    res = await sync_company_jobs(comp, db, client=c1)
                    self.assertEqual(res.total_global, 3)
                    self.assertEqual(res.india_matched, 2)
                    self.assertEqual(res.date_kept, 1)
                    self.assertEqual(res.last_sync_status, "success")
                    self.assertEqual(
                        res.last_sync_message,
                        "Fetched 3 jobs; 2 matched India; 1 kept after date filter",
                    )
                    self.assertEqual(comp.last_sync_message, res.last_sync_message)

                # 2. HTTP 404 reports real HTTP 404 diagnostic instead of "0 active openings"
                def not_found_handler(req: httpx.Request) -> httpx.Response:
                    return httpx.Response(404, request=req)

                async with httpx.AsyncClient(transport=httpx.MockTransport(not_found_handler)) as c2:
                    with self.assertRaises(RuntimeError) as ctx_404:
                        await sync_company_jobs(comp, db, client=c2)
                    self.assertIn("HTTP 404", str(ctx_404.exception))
                    self.assertIn("verify ats_slug", str(ctx_404.exception))
                    await db.refresh(comp)
                    self.assertEqual(comp.last_sync_status, "error")
                    self.assertIn("HTTP 404", comp.last_sync_message or "")

                # 3. Timeout reports "Timeout after 10s"
                def timeout_handler(req: httpx.Request) -> httpx.Response:
                    raise httpx.ReadTimeout("timed out", request=req)

                async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as c3:
                    with self.assertRaises(RuntimeError) as ctx_to:
                        await sync_company_jobs(comp, db, client=c3)
                    self.assertEqual(str(ctx_to.exception), "Timeout after 10s")
                    await db.refresh(comp)
                    self.assertEqual(comp.last_sync_message, "Timeout after 10s")
            finally:
                await db.execute(delete(Job).where(Job.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.commit()
            await engine.dispose()

    async def test_greenhouse_sync_filters_india_single_min_and_closes_removed_jobs(self) -> None:
        comp_id = uuid.uuid4()
        slug = f"gh-sync-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        run_phase = {"step": 1}

        def handler(_request: httpx.Request) -> httpx.Response:
            if run_phase["step"] == 1:
                jobs_payload = [
                    {
                        "id": 1001,
                        "title": "Senior Backend Engineer",
                        "location": {"name": "Bengaluru, India"},
                        "absolute_url": "https://boards.greenhouse.io/ghdemo/jobs/1001",
                        "updated_at": now_iso,
                        "departments": [{"name": "Platform"}],
                        "content": "<p>Build Python and PostgreSQL services.</p><p>3-5 years of backend experience required.</p>",
                    },
                    {
                        "id": 1002,
                        "title": "Product Engineer",
                        "location": {"name": "Hyderabad, India"},
                        "absolute_url": "https://boards.greenhouse.io/ghdemo/jobs/1002",
                        "updated_at": now_iso,
                        "departments": [{"name": "Core"}],
                        "content": "<p>2+ years React & TypeScript experience.</p>",
                    },
                    {
                        "id": 1003,
                        "title": "US Operations Lead",
                        "location": {"name": "San Francisco, CA"},
                        "absolute_url": "https://boards.greenhouse.io/ghdemo/jobs/1003",
                        "updated_at": now_iso,
                        "content": "<p>5+ years experience in Indianapolis and SF.</p>",
                    },
                ]
            else:
                # 1002 removed from live feed -> must become is_active = False (jobs_closed = 1)
                jobs_payload = [
                    {
                        "id": 1001,
                        "title": "Senior Backend Engineer (Updated)",
                        "location": {"name": "Bengaluru, India"},
                        "absolute_url": "https://boards.greenhouse.io/ghdemo/jobs/1001",
                        "updated_at": now_iso,
                        "departments": [{"name": "Platform"}],
                        "content": "<p>Build FastAPI and PostgreSQL systems. 5+ years of experience.</p>",
                    }
                ]
            return httpx.Response(200, json={"jobs": jobs_payload})

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"GHDemo-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://boards.greenhouse.io/ghdemo",
                    ats_type="greenhouse",
                    ats_slug="ghdemo",
                    active_jobs_count=0,
                    is_active=True,
                )
                db.add(comp)
                await db.commit()
                await db.refresh(comp)

                transport = httpx.MockTransport(handler)
                async with httpx.AsyncClient(transport=transport) as client:
                    res1 = await sync_company_jobs(comp, db, client=client)
                    self.assertEqual(res1.jobs_added, 2)
                    self.assertEqual(res1.jobs_updated, 0)
                    self.assertEqual(res1.jobs_closed, 0)
                    self.assertEqual(res1.active_jobs_count, 2)
                    self.assertIsNotNone(comp.last_synced_at)

                    db_jobs_1 = (
                        await db.execute(select(Job).where(Job.company_id == comp_id))
                    ).scalars().all()
                    self.assertEqual(len(db_jobs_1), 2)
                    for job in db_jobs_1:
                        self.assertIsNone(job.experience_max_years)
                        if job.experience_min_years is not None:
                            self.assertEqual(job.experience_label, f"{job.experience_min_years}+ yrs")

                    # Re-sync after job 1002 closes on ATS
                    run_phase["step"] = 2
                    res2 = await sync_company_jobs(comp, db, client=client)
                    self.assertEqual(res2.jobs_added, 0)
                    self.assertEqual(res2.jobs_updated, 1)
                    self.assertEqual(res2.jobs_closed, 1)
                    self.assertEqual(res2.active_jobs_count, 1)

                    closed_job = (
                        await db.execute(
                            select(Job).where(Job.company_id == comp_id, Job.external_job_id == "1002")
                        )
                    ).scalar_one()
                    self.assertFalse(closed_job.is_active)
            finally:
                await db.execute(delete(Job).where(Job.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.commit()
            await engine.dispose()

    async def test_lever_smartrecruiters_ashby_workday_amazon_adapters(self) -> None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        now_iso = datetime.now(timezone.utc).isoformat()
        recent_date_str = datetime.now(timezone.utc).strftime("%B %d, %Y")

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if "api.lever.co" in url:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "lev-1",
                            "text": "Data Engineer",
                            "hostedUrl": "https://jobs.lever.co/levdemo/lev-1",
                            "categories": {"location": "Pune, India", "team": "Data"},
                            "descriptionPlain": "4+ years of SQL and Python experience.",
                            "createdAt": now_ms,
                        }
                    ],
                )
            if "api.smartrecruiters.com" in url and url.endswith("/postings?limit=100&offset=0&country=in"):
                return httpx.Response(
                    200,
                    json={
                        "totalFound": 1,
                        "content": [
                            {
                                "id": "sr-1",
                                "name": "Cloud SRE",
                                "releasedDate": now_iso,
                                "location": {"city": "Chennai", "country": "IN", "fullLocation": "Chennai, India"},
                            }
                        ],
                    },
                )
            if "api.smartrecruiters.com" in url and url.endswith("/postings/sr-1"):
                return httpx.Response(
                    200,
                    json={
                        "postingUrl": "https://jobs.smartrecruiters.com/SRDemo/sr-1",
                        "jobAd": {
                            "sections": {
                                "jobDescription": {"text": "<p>Kubernetes & AWS reliability.</p>"},
                                "qualifications": {"text": "<p>5+ years of SRE experience.</p>"},
                            }
                        },
                    },
                )
            if "api.ashbyhq.com" in url:
                return httpx.Response(
                    200,
                    json={
                        "jobs": [
                            {
                                "id": "ash-1",
                                "title": "Frontend Engineer",
                                "location": "Gurugram, India",
                                "jobUrl": "https://jobs.ashbyhq.com/ashdemo/ash-1",
                                "descriptionPlain": "3+ years React experience.",
                                "publishedAt": now_iso,
                                "isListed": True,
                            }
                        ]
                    },
                )
            if "myworkdayjobs.com" in url and url.endswith("/jobs"):
                return httpx.Response(
                    200,
                    json={
                        "total": 1,
                        "jobPostings": [
                            {
                                "title": "Staff Security Engineer",
                                "externalPath": "/job/Bengaluru/Staff-Security_R123",
                                "locationsText": "Bengaluru, India",
                                "postedOn": "Posted Today",
                                "bulletFields": ["R123"],
                            }
                        ],
                    },
                )
            if "myworkdayjobs.com" in url and "Staff-Security_R123" in url:
                return httpx.Response(
                    200,
                    json={
                        "jobPostingInfo": {
                            "jobDescription": "<p>8+ years application security architecture.</p>",
                            "location": "Bengaluru, India",
                            "externalUrl": "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Bengaluru/Staff-Security_R123",
                        }
                    },
                )
            if "amazon.jobs/en/search.json" in url:
                return httpx.Response(
                    200,
                    json={
                        "hits": 1,
                        "jobs": [
                            {
                                "id_icims": "AMZ-999",
                                "title": "SDE II",
                                "locations": [json.dumps({"normalizedLocation": "Hyderabad, India"})],
                                "description": "<p>Distributed services in Java.</p>",
                                "basic_qualifications": "<ul><li>3+ years of software development experience</li></ul>",
                                "preferred_qualifications": "",
                                "job_path": "/en/jobs/AMZ-999/sde-ii",
                                "posted_date": recent_date_str,
                            }
                        ],
                    },
                )
            return httpx.Response(404, json={"detail": f"Unhandled mock URL: {url}"})

        created_cids: list[uuid.UUID] = []
        async with AsyncSessionLocal() as db:
            try:
                configs = [
                    ("LeverCo", "lever", "levdemo", "https://jobs.lever.co/levdemo"),
                    ("SRCo", "smartrecruiters", "SRDemo", "https://jobs.smartrecruiters.com/SRDemo"),
                    ("AshbyCo", "ashby", "ashdemo", "https://jobs.ashbyhq.com/ashdemo"),
                    ("WorkdayCo", "workday", "acme/Careers", "https://acme.wd5.myworkdayjobs.com/en-US/Careers"),
                    ("AmazonMock", "amazon", "amazon", "https://www.amazon.jobs/en/search?country=IND"),
                ]
                transport = httpx.MockTransport(handler)
                async with httpx.AsyncClient(transport=transport) as client:
                    for base_name, ats_t, ats_s, curl in configs:
                        cid = uuid.uuid4()
                        created_cids.append(cid)
                        slug = f"mock-{ats_t}-{uuid.uuid4().hex[:6]}"
                        comp = Company(
                            id=cid,
                            name=f"{base_name}-{slug[-4:]}",
                            slug=slug,
                            career_portal_url=curl,
                            ats_type=ats_t,
                            ats_slug=ats_s,
                            active_jobs_count=0,
                            is_active=True,
                        )
                        db.add(comp)
                        await db.commit()
                        await db.refresh(comp)

                        res = await sync_company_jobs(comp, db, client=client)
                        self.assertEqual(res.jobs_added, 1, msg=f"Failed on {ats_t}")
                        self.assertEqual(res.active_jobs_count, 1)

                        saved_job = (
                            await db.execute(select(Job).where(Job.company_id == cid))
                        ).scalar_one()
                        self.assertIsNone(saved_job.experience_max_years)
                        self.assertTrue((saved_job.description or "").strip())
                        self.assertTrue(saved_job.apply_url.startswith("http"))
            finally:
                if created_cids:
                    await db.execute(delete(Job).where(Job.company_id.in_(created_cids)))
                    await db.execute(delete(Company).where(Company.id.in_(created_cids)))
                    await db.commit()
            await engine.dispose()

    async def test_admin_add_and_sync_and_single_sync_endpoints(self) -> None:
        # Ensure router enforces require_admin / get_current_admin_user globally
        dep_calls = [getattr(dep.dependency, "__name__", "") for dep in admin_router.dependencies]
        self.assertIn("get_current_admin_user", dep_calls)

        unique_suffix = uuid.uuid4().hex[:6]
        comp_name = f"LinearTest{unique_suffix}"
        slug = f"lineartest{unique_suffix}"

        async def fake_sync(comp: Company, db_sess: AsyncSession) -> CompanySyncResult:
            now = datetime.now(timezone.utc)
            comp.last_synced_at = now
            comp.last_sync_status = "success"
            comp.last_sync_message = "Fetched 4 jobs; 4 matched India; 4 kept after date filter"
            comp.active_jobs_count = 4
            await db_sess.commit()
            await db_sess.refresh(comp)
            return CompanySyncResult(
                company=comp,
                ats_type=comp.ats_type or "ashby",
                ats_slug=comp.ats_slug,
                jobs_fetched=4,
                total_global=4,
                india_matched=4,
                date_kept=4,
                jobs_added=4,
                jobs_updated=0,
                jobs_closed=0,
                active_jobs_count=4,
                last_synced_at=now,
                last_sync_status="success",
                last_sync_message="Fetched 4 jobs; 4 matched India; 4 kept after date filter",
            )

        async with AsyncSessionLocal() as db:
            created_id: uuid.UUID | None = None
            try:
                with (
                    patch("app.api.v1.endpoints.admin.sync_company_jobs", new=AsyncMock(side_effect=fake_sync)),
                    patch("app.api.v1.endpoints.admin._upsert_registry_json_company"),
                ):
                    add_resp = await add_and_sync_company(
                        AdminAddAndSyncRequest(
                            name=comp_name,
                            careers_url="https://jobs.ashbyhq.com/linear",
                        ),
                        db=db,
                    )
                    created_id = add_resp.company.id
                    self.assertIsNotNone(created_id)
                    self.assertEqual(add_resp.company.ats_type, "ashby")
                    self.assertEqual(add_resp.company.ats_slug, "linear")
                    self.assertEqual(add_resp.jobs_added, 4)

                    sync_resp = await sync_single_company(str(created_id), db=db)
                    self.assertEqual(sync_resp.company.id, created_id)
                    self.assertEqual(sync_resp.jobs_added, 4)

                    with self.assertRaises(HTTPException) as ctx_404:
                        await sync_single_company(str(uuid.uuid4()), db=db)
                    self.assertEqual(ctx_404.exception.status_code, 404)
            finally:
                await db.execute(delete(Company).where(Company.slug == slug))
                await db.commit()
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()
