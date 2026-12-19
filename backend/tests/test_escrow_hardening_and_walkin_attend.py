"""Verification tests for escrow hardening, IST timezone normalization, and walk-in attendance."""
from __future__ import annotations

import unittest
import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.api.jobs import IST_ZONE, toggle_walkin_attendance
from app.api.referrals import claim_referral_request, _ensure_no_duplicate_active_request
from app.db.models import (
    Company,
    Job,
    PaymentTransaction,
    ReferralRequest,
    ReferrerVerification,
    User,
    UserNotification,
)
from app.db.session import AsyncSessionLocal
from app.fetchers.utils import extract_city_names, normalize_india_locations
from app.services.job_ingestion_service import normalize_raw_job
from app.services.sla_service import (
    refund_open_requests_for_closed_jobs,
    release_stale_claimed_requests,
)


class CityNormalizationAndISTTests(unittest.TestCase):
    def test_india_city_aliases_normalized(self) -> None:
        raw_locs = ["Bangalore, Karnataka, IN", "Gurgaon, Haryana", "Bombay, Maharashtra", "Calcutta, WB"]
        norm_locs = normalize_india_locations(raw_locs, filter_to_india=True)
        cities = extract_city_names(norm_locs)
        self.assertEqual(cities, ["Bengaluru", "Gurugram", "Mumbai", "Kolkata"])

        normalized_job = normalize_raw_job(
            {
                "external_job_id": "test-city-alias-1",
                "company_name": "Razorpay",
                "title": "Senior Backend Engineer",
                "locations": ["Bangalore, India", "Bombay, India", "Calcutta, India", "Gurgaon, India"],
                "apply_url": "https://razorpay.com/jobs/1",
            }
        )
        self.assertEqual(
            normalized_job.city_names,
            ["Bengaluru", "Mumbai", "Kolkata", "Gurugram"],
        )

    def test_ist_timezone_is_asia_kolkata(self) -> None:
        from app.api.jobs import IST_ZONE as JOBS_IST
        from app.core.timezone import IST_ZONE as CORE_IST
        from app.services.maintenance_service import IST_ZONE as MAINT_IST

        self.assertEqual(JOBS_IST, CORE_IST)
        self.assertEqual(MAINT_IST, CORE_IST)
        self.assertEqual(datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc).astimezone(CORE_IST).utcoffset(), timedelta(hours=5, minutes=30))


class EscrowAndWalkinAttendIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_escrow_hardening_and_walkin_attend_toggle(self) -> None:
        suffix = uuid.uuid4().hex[:10]
        created_user_ids: list[uuid.UUID] = []
        created_company_id: uuid.UUID | None = None

        async with AsyncSessionLocal() as db:
            try:
                company = Company(
                    name=f"HardeningTestCorp-{suffix}",
                    slug=f"hardening-test-{suffix}",
                    career_portal_url="https://example.com/careers",
                    is_active=True,
                )
                db.add(company)
                await db.flush()
                created_company_id = company.id

                cand = User(
                    email=f"cand-{suffix}@example.com",
                    full_name="Candidate One",
                    phone="+919876543210",
                    role_mode="candidate",
                    wallet_credits_inr=0,
                )
                ref1 = User(
                    email=f"ref1-{suffix}@example.com",
                    full_name="Referrer One",
                    role_mode="referrer",
                    wallet_credits_inr=0,
                )
                ref2 = User(
                    email=f"ref2-{suffix}@example.com",
                    full_name="Referrer Two",
                    role_mode="referrer",
                    wallet_credits_inr=0,
                )
                db.add_all([cand, ref1, ref2])
                await db.flush()
                created_user_ids = [cand.id, ref1.id, ref2.id]

                for idx, ref_user in enumerate((ref1, ref2), start=1):
                    verif = ReferrerVerification(
                        user_id=ref_user.id,
                        company_id=company.id,
                        work_email=f"emp{idx}-{suffix}@hardeningtest.com",
                        work_email_verified=True,
                        verification_status="approved",
                    )
                    db.add(verif)
                await db.flush()

                # Load relationships onto ref1/ref2/cand
                await db.refresh(cand)
                ref1_full = (
                    await db.execute(select(User).where(User.id == ref1.id))
                ).scalar_one()
                ref2_full = (
                    await db.execute(select(User).where(User.id == ref2.id))
                ).scalar_one()
                # Attach verification explicitly on detached-friendly access
                ref1_full.referrer_verification = (
                    await db.execute(
                        select(ReferrerVerification).where(ReferrerVerification.user_id == ref1.id)
                    )
                ).scalar_one()
                ref2_full.referrer_verification = (
                    await db.execute(
                        select(ReferrerVerification).where(ReferrerVerification.user_id == ref2.id)
                    )
                ).scalar_one()
                cand_verif = ReferrerVerification(
                    user_id=cand.id,
                    company_id=company.id,
                    work_email=f"cand-{suffix}@hardeningtest.com",
                    work_email_verified=True,
                    verification_status="approved",
                )
                db.add(cand_verif)
                await db.flush()
                cand.referrer_verification = cand_verif

                job = Job(
                    company_id=company.id,
                    external_job_id=f"EXT-{suffix}",
                    title="Senior Backend Engineer",
                    normalized_role="Backend",
                    locations=["Bengaluru, India"],
                    workplace_type="Hybrid",
                    skills=["Python"],
                    apply_url="https://example.com/jobs/1",
                    is_active=True,
                )
                walkin_job = Job(
                    company_id=company.id,
                    external_job_id=f"walkin-test-{suffix}",
                    title="Walk-in Drive Software Engineer",
                    normalized_role="Backend",
                    locations=["Bengaluru, India"],
                    workplace_type="On-site",
                    skills=["Java"],
                    apply_url="https://example.com/walkin/1",
                    is_active=True,
                    is_walkin=True,
                    walkin_date=datetime.now(IST_ZONE).date() + timedelta(days=2),
                    walkin_venue="Manyata Tech Park, Bengaluru",
                    walkin_city="Bengaluru",
                )
                db.add_all([job, walkin_job])
                await db.flush()

                req = ReferralRequest(
                    job_id=job.id,
                    company_id=company.id,
                    candidate_id=cand.id,
                    status="open_for_referrers",
                    candidate_pitch="Strong Python/FastAPI backend engineer.",
                    match_score=85,
                    matched_skills=["Python"],
                    missing_skills=[],
                    fee_amount_inr=499,
                    expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
                )
                db.add(req)
                await db.flush()
                payment = PaymentTransaction(
                    referral_request_id=req.id,
                    candidate_id=cand.id,
                    gateway="razorpay",
                    gateway_order_id=f"ord_{suffix}",
                    amount_inr=499,
                    currency="INR",
                    escrow_status="held_in_escrow",
                )
                db.add(payment)
                await db.commit()

                # 1. Duplicate active request guard (same company_id + external_job_id -> HTTP 400)
                with self.assertRaises(HTTPException) as dup_ctx:
                    await _ensure_no_duplicate_active_request(
                        db,
                        candidate_id=cand.id,
                        company_id=company.id,
                        external_job_id=job.external_job_id,
                    )
                self.assertEqual(dup_ctx.exception.status_code, 400)

                # 2. Self-referral block (HTTP 400)
                with self.assertRaises(HTTPException) as self_ctx:
                    await claim_referral_request(req.id, current_user=cand, db=db)
                self.assertEqual(self_ctx.exception.status_code, 400)

                # 3. Atomic claim lock: ref1 succeeds, ref2 gets HTTP 409
                claimed_out = await claim_referral_request(req.id, current_user=ref1_full, db=db)
                self.assertEqual(claimed_out.status, "claimed_in_progress")
                with self.assertRaises(HTTPException) as race_ctx:
                    await claim_referral_request(req.id, current_user=ref2_full, db=db)
                self.assertEqual(race_ctx.exception.status_code, 409)

                # 4. 6-hour claim release back to open_for_referrers
                req_db = (
                    await db.execute(select(ReferralRequest).where(ReferralRequest.id == req.id))
                ).scalar_one()
                req_db.claimed_at = datetime.now(timezone.utc) - timedelta(hours=7)
                await db.commit()
                released_cnt = await release_stale_claimed_requests(db, commit=True)
                self.assertGreaterEqual(released_cnt, 1)
                await db.refresh(req_db)
                self.assertEqual(req_db.status, "open_for_referrers")
                self.assertIsNone(req_db.claimed_by_referrer_id)
                self.assertIsNone(req_db.claimed_at)

                # 5. Dead-job auto-refund credits wallet + creates notification
                job_db = (await db.execute(select(Job).where(Job.id == job.id))).scalar_one()
                job_db.is_active = False
                await db.commit()
                refunded_cnt = await refund_open_requests_for_closed_jobs(db, [job.id], commit=True)
                self.assertEqual(refunded_cnt, 1)
                await db.refresh(req_db)
                cand_db = (await db.execute(select(User).where(User.id == cand.id))).scalar_one()
                notif = (
                    await db.execute(
                        select(UserNotification).where(UserNotification.user_id == cand.id)
                    )
                ).scalar_one_or_none()
                self.assertEqual(req_db.status, "refunded_job_closed")
                self.assertEqual(cand_db.wallet_credits_inr, 499)
                self.assertIsNotNone(notif)

                # 6. Walk-in 'I'm Attending' toggle on & off
                r_on = await toggle_walkin_attendance(walkin_job.id, current_user=cand_db, db=db)
                self.assertTrue(r_on.user_attending)
                self.assertEqual(r_on.attendee_count, 1)
                r_off = await toggle_walkin_attendance(walkin_job.id, current_user=cand_db, db=db)
                self.assertFalse(r_off.user_attending)
                self.assertEqual(r_off.attendee_count, 0)
            finally:
                if created_user_ids:
                    await db.execute(
                        delete(UserNotification).where(UserNotification.user_id.in_(created_user_ids))
                    )
                if created_company_id is not None:
                    await db.execute(delete(Company).where(Company.id == created_company_id))
                if created_user_ids:
                    await db.execute(delete(User).where(User.id.in_(created_user_ids)))
                await db.commit()


if __name__ == "__main__":
    unittest.main()
