"""Tests for GET /api/v1/jobs/lookup-for-checkout endpoint."""
from __future__ import annotations

import unittest
from pathlib import Path
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException
import httpx
from sqlalchemy import delete

from app.api.jobs import hydrate_job_description_endpoint, lookup_job_for_checkout
from app.api.referrals import RESUMES_DIR, _resolve_user_resume_snapshot, _serialize_referral
from app.core.config import get_settings
from app.db.models import CandidateProfile, Company, Job, ReferralRequest, User
from app.db.session import AsyncSessionLocal, engine
from app.services.job_description_hydrator import (
    clear_hydration_cooldown,
    hydrate_job_description,
    is_placeholder_description,
    mark_hydration_attempted,
    should_attempt_hydration,
)


class CheckoutLookupTests(unittest.IsolatedAsyncioTestCase):
    async def test_lookup_for_checkout_returns_itemized_pricing_and_blocks_inactive(self) -> None:
        comp_id = uuid.uuid4()
        active_job_id = uuid.uuid4()
        closed_job_id = uuid.uuid4()
        slug = f"checkout-test-{uuid.uuid4().hex[:8]}"
        ext_active = f"EXT-{uuid.uuid4().hex[:6]}"
        ext_closed = f"EXT-CLOSED-{uuid.uuid4().hex[:6]}"

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"CheckoutCo-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://checkoutco.example.com/jobs",
                    active_jobs_count=1,
                    is_active=True,
                )
                active_job = Job(
                    id=active_job_id,
                    company_id=comp_id,
                    external_job_id=ext_active,
                    title="Principal Routing Engineer",
                    description=(
                        "About the role\nBuild high-scale L3 routing protocols.\n\n"
                        "Qualifications\n"
                        "- 8+ years of BGP/OSPF/ISIS & Segment Routing experience\n"
                        "- Bachelor's degree in Computer Science or equivalent\n"
                    ),
                    normalized_role="Backend",
                    locations=["Bengaluru, India"],
                    workplace_type="Hybrid",
                    experience_min_years=8,
                    experience_max_years=None,
                    experience_label="8+ yrs",
                    skills=["BGP", "OSPF", "ISIS", "EVPN"],
                    apply_url="https://checkoutco.example.com/jobs/2033001",
                    posted_at=datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc),
                    is_active=True,
                    source_type="synced_portal",
                    is_walkin=False,
                )
                closed_job = Job(
                    id=closed_job_id,
                    company_id=comp_id,
                    external_job_id=ext_closed,
                    title="Closed Role",
                    description="Expired",
                    normalized_role="Backend",
                    locations=["Pune, India"],
                    workplace_type="On-site",
                    skills=[],
                    apply_url="https://checkoutco.example.com/jobs/closed",
                    is_active=False,
                    source_type="synced_portal",
                    is_walkin=False,
                )
                db.add_all([comp, active_job, closed_job])
                await db.commit()

                # 1. Case-insensitive orgName lookup by external_job_id
                out = await lookup_job_for_checkout(
                    orgName=comp.name.lower(),
                    externalJobId=ext_active,
                    db=db,
                )
                settings = get_settings()
                expected_fee = round(float(settings.referral_fee_inr), 2)
                expected_gst = round(expected_fee * 0.18, 2)
                expected_total = round(expected_fee + expected_gst, 2)

                self.assertEqual(out.id, active_job_id)
                self.assertEqual(out.external_job_id, ext_active)
                self.assertEqual(out.min_experience_years, 8)
                self.assertIsNone(out.max_experience_years)
                self.assertEqual(out.experience_label, "8+ years")
                self.assertEqual(out.work_mode, "Hybrid")
                self.assertEqual(out.posted_at, "Dec 17, 2026")
                self.assertEqual(out.referral_fee_inr, expected_fee)
                self.assertEqual(out.gst_amount_inr, expected_gst)
                self.assertEqual(out.platform_fee_inr, 0.0)
                self.assertEqual(out.total_payable_inr, expected_total)
                self.assertGreaterEqual(len(out.qualifications), 2)
                self.assertIn("BGP", out.required_skills)

                # 2. Inactive job rejects with 404 ("This role has closed")
                with self.assertRaises(HTTPException) as ctx_closed:
                    await lookup_job_for_checkout(
                        orgName=comp.name,
                        externalJobId=ext_closed,
                        db=db,
                    )
                self.assertEqual(ctx_closed.exception.status_code, 404)
                self.assertIn("closed", str(ctx_closed.exception.detail).lower())
            finally:
                await db.execute(delete(Job).where(Job.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.commit()
            await engine.dispose()

    async def test_hydrator_detects_placeholders_and_persists_amazon_json(self) -> None:
        self.assertTrue(is_placeholder_description(None))
        self.assertTrue(is_placeholder_description("Short text"))
        self.assertTrue(
            is_placeholder_description(
                "Full role summary is hosted on Amazon's official career portal. Click Review original to inspect the full requisition."
            )
        )

        comp_id = uuid.uuid4()
        job_id = uuid.uuid4()
        slug = f"amz-hydrate-{uuid.uuid4().hex[:8]}"

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id_icims": "999888777",
                            "description": (
                                "<p>We are looking for a skilled Tech Sourcer to partner with "
                                "engineering leaders across India to source top Backend, Python, "
                                "and Distributed Systems talent at Amazon scale.</p>"
                            ),
                            "basic_qualifications": "<ul><li>3+ years of technical sourcing experience</li><li>Bachelor's degree</li></ul>",
                            "preferred_qualifications": "<ul><li>Experience with AWS and PostgreSQL hiring</li></ul>",
                        }
                    ]
                },
            )

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"AmazonTest-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://www.amazon.jobs",
                    active_jobs_count=1,
                    is_active=True,
                )
                job = Job(
                    id=job_id,
                    company_id=comp_id,
                    external_job_id="999888777",
                    title="Tech Sourcer",
                    description="Full role summary is hosted on Amazon's official career portal.",
                    normalized_role="Other",
                    locations=["Bengaluru, India"],
                    workplace_type="Hybrid",
                    skills=[],
                    apply_url="https://www.amazon.jobs/en/jobs/999888777/tech-sourcer",
                    is_active=True,
                    source_type="synced_portal",
                    is_walkin=False,
                )
                db.add_all([comp, job])
                await db.commit()

                transport = httpx.MockTransport(handler)
                async with httpx.AsyncClient(transport=transport) as client:
                    hydrated = await hydrate_job_description(job, db, client=client, commit=True)

                self.assertIn("We are looking for a skilled Tech Sourcer", hydrated.description or "")
                self.assertIn("3+ years of technical sourcing experience", hydrated.description or "")
                self.assertFalse(is_placeholder_description(hydrated.description))
                self.assertEqual(hydrated.experience_min_years, 3)
                self.assertIsNone(hydrated.experience_max_years)
                self.assertIn("Python", hydrated.skills)
            finally:
                await db.execute(delete(Job).where(Job.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.commit()
            await engine.dispose()

    async def test_lookup_non_blocking_flag_and_24h_failure_cooldown(self) -> None:
        comp_id = uuid.uuid4()
        job_id = uuid.uuid4()
        slug = f"cooldown-{uuid.uuid4().hex[:8]}"
        ext_id = f"CD-{uuid.uuid4().hex[:6]}"
        clear_hydration_cooldown(job_id)

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"CooldownCo-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://cooldown.example.com/jobs",
                    active_jobs_count=1,
                    is_active=True,
                )
                job = Job(
                    id=job_id,
                    company_id=comp_id,
                    external_job_id=ext_id,
                    title="Platform Engineer",
                    description=None,
                    normalized_role="Backend",
                    locations=["Bengaluru, India"],
                    workplace_type="Hybrid",
                    skills=[],
                    apply_url="https://cooldown.example.com/jobs/123",
                    is_active=True,
                    source_type="synced_portal",
                    is_walkin=False,
                )
                db.add_all([comp, job])
                await db.commit()

                # 1. Lookup returns immediately with needs_description_hydration=True
                out1 = await lookup_job_for_checkout(
                    orgName=comp.name,
                    externalJobId=ext_id,
                    db=db,
                )
                self.assertTrue(out1.needs_description_hydration)
                self.assertEqual(out1.description, "")

                # 2. Simulate recent failed attempt -> cooldown active for 24h
                mark_hydration_attempted(job_id)
                self.assertFalse(should_attempt_hydration(job_id))

                res_cached = await hydrate_job_description_endpoint(job_id=job_id, db=db)
                self.assertFalse(res_cached.hydrated)
                self.assertTrue(res_cached.cached_cooldown)

                # Subsequent lookup suppresses redundant background fetch during 24h cooldown
                out2 = await lookup_job_for_checkout(
                    orgName=comp.name,
                    externalJobId=ext_id,
                    db=db,
                )
                self.assertFalse(out2.needs_description_hydration)
            finally:
                clear_hydration_cooldown(job_id)
                await db.execute(delete(Job).where(Job.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.commit()
            await engine.dispose()

    def test_per_request_tailored_resume_snapshot_and_ownership_guard(self) -> None:
        uid = uuid.uuid4()
        other_uid = uuid.uuid4()
        RESUMES_DIR.mkdir(parents=True, exist_ok=True)
        default_file = RESUMES_DIR / f"{uid}_default.pdf"
        tailored_file = RESUMES_DIR / f"{uid}_tailored_abc123.pdf"
        other_file = RESUMES_DIR / f"{other_uid}_secret.pdf"
        default_file.write_bytes(b"%PDF-1.4\n%default\n")
        tailored_file.write_bytes(b"%PDF-1.4\n%tailored\n")
        other_file.write_bytes(b"%PDF-1.4\n%other\n")

        try:
            user = User(id=uid, email=f"u_{uid.hex[:6]}@example.com", full_name="Test User", role_mode="candidate", is_admin=False)
            profile = CandidateProfile(
                user_id=uid,
                total_experience_years=4.0,
                resume_file_path=str(default_file),
                resume_extracted_text="Default profile skills",
                skills=["Python"],
            )

            # 1. Valid user-owned tailored resume_url overrides profile default cleanly
            snap_path, _ = _resolve_user_resume_snapshot(
                user, profile, f"/uploads/resumes/{tailored_file.name}?t=1700000000"
            )
            self.assertEqual(Path(snap_path or "").name, tailored_file.name)

            # 2. Spoofed other-user resume_url is rejected and falls back to profile default
            fallback_path, _ = _resolve_user_resume_snapshot(
                user, profile, f"/uploads/resumes/{other_file.name}"
            )
            self.assertEqual(Path(fallback_path or "").name, default_file.name)

            # 3. Referrer serialization exposes the per-request tailored PDF over profile default
            user.candidate_profile = profile
            comp = Company(id=uuid.uuid4(), name="Acme", slug="acme", career_portal_url="https://acme.example.com")
            job = Job(
                id=uuid.uuid4(),
                company_id=comp.id,
                external_job_id="REQ-1",
                title="Backend Engineer",
                normalized_role="Backend",
                locations=["Bengaluru"],
                workplace_type="Hybrid",
                skills=["Python"],
                apply_url="https://acme.example.com/1",
                source_type="synced_portal",
            )
            req = ReferralRequest(
                id=uuid.uuid4(),
                job_id=job.id,
                company_id=comp.id,
                candidate_id=uid,
                status="open_for_referrers",
                candidate_pitch="Test pitch for referral",
                match_score=90,
                matched_skills=["Python"],
                missing_skills=[],
                resume_file_path=snap_path,
                resume_extracted_text="Tailored text",
                fee_amount_inr=499,
                created_at=datetime.now(timezone.utc),
            )
            req.company = comp
            req.job = job
            req.candidate = user
            out = _serialize_referral(req, include_candidate=True)
            assert out.candidate is not None
            self.assertEqual(out.candidate.resume_filename, tailored_file.name)
            self.assertEqual(out.candidate.resume_url, f"/uploads/resumes/{tailored_file.name}")
        finally:
            default_file.unlink(missing_ok=True)
            tailored_file.unlink(missing_ok=True)
            other_file.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
