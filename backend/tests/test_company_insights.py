"""Integration tests for Anonymous Company Interview & Compensation Insights."""
from __future__ import annotations

import unittest
import uuid

from fastapi import HTTPException
from sqlalchemy import delete

from app.api.v1.endpoints.insights import (
    CompanyInsightCreate,
    CompanyInsightOut,
    InterviewRoundItem,
    admin_delete_insight,
    create_company_insight,
    list_company_insights,
    toggle_insight_helpful,
)
from app.db.models import (
    Company,
    CompanyInsight,
    CompanyInsightUpvote,
    ReferrerVerification,
    User,
)
from app.db.session import AsyncSessionLocal, engine


class CompanyInsightsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_anonymity_badges_rate_limit_upvotes_summary_and_admin_delete(self) -> None:
        uid_emp = uuid.uuid4()
        uid_cand = uuid.uuid4()
        uid_admin = uuid.uuid4()
        comp_id = uuid.uuid4()
        slug = f"insights-test-{uuid.uuid4().hex[:8]}"

        async with AsyncSessionLocal() as db:
            try:
                comp = Company(
                    id=comp_id,
                    name=f"AcmeInsights-{slug[-4:]}",
                    slug=slug,
                    career_portal_url="https://acme.example.com/jobs",
                    active_jobs_count=0,
                    is_active=True,
                )
                emp_user = User(
                    id=uid_emp,
                    email=f"emp_{slug}@gmail.com",
                    full_name="Secret Employee Name",
                    role_mode="referrer",
                    is_admin=False,
                )
                cand_user = User(
                    id=uid_cand,
                    email=f"cand_{slug}@gmail.com",
                    full_name="Secret Candidate Name",
                    role_mode="candidate",
                    is_admin=False,
                )
                admin_user = User(
                    id=uid_admin,
                    email=f"admin_{slug}@referhub.in",
                    full_name="Admin Mod",
                    role_mode="candidate",
                    is_admin=True,
                )
                verif = ReferrerVerification(
                    user_id=uid_emp,
                    company_id=comp_id,
                    work_email=f"emp@{slug}.com",
                    work_email_verified=True,
                    verification_status="approved",
                )
                db.add_all([comp, emp_user, cand_user, admin_user, verif])
                await db.commit()

                # 1. Verified corporate employee insight
                created_emp = await create_company_insight(
                    company_id=comp_id,
                    payload=CompanyInsightCreate(
                        role_title="SDE-2 (Backend)",
                        experience_years=4,
                        location="Bangalore",  # should normalize -> Bengaluru
                        interview_outcome="Offer Received",
                        difficulty="Hard",
                        rounds_summary=[
                            InterviewRoundItem(round="Online Assessment", topics="2 Graph/DP problems"),
                            InterviewRoundItem(round="System Design (HLD)", topics="Rate limiter"),
                        ],
                        interview_tips="<script>alert(1)</script>Focus on concurrency and scalability.",
                        base_ctc_lpa=30.0,
                        total_ctc_lpa=45.0,
                    ),
                    current_user=emp_user,
                    db=db,
                )
                self.assertEqual(created_emp.contributor_badge, f"Verified {comp.name} Employee")
                self.assertEqual(created_emp.location, "Bengaluru")
                self.assertEqual(created_emp.experience_label, "4+ yrs")
                self.assertNotIn("<script>", created_emp.interview_tips)

                # Verify zero PII keys exist in serialized schema
                dumped = created_emp.model_dump()
                for forbidden in ("author_user_id", "user_id", "email", "full_name", "linkedin_url"):
                    self.assertNotIn(forbidden, dumped)
                self.assertNotIn("Secret Employee Name", str(dumped))
                self.assertNotIn(f"emp_{slug}@gmail.com", str(dumped))

                # 2. Anonymous candidate insight
                created_cand = await create_company_insight(
                    company_id=comp_id,
                    payload=CompanyInsightCreate(
                        role_title="Data Engineer",
                        experience_years=2,
                        location="Hyderabad",
                        interview_outcome="Rejected",
                        difficulty="Medium",
                        rounds_summary=[
                            InterviewRoundItem(round="DSA", topics="SQL + Spark optimization"),
                        ],
                        interview_tips="Brush up on window functions.",
                        base_ctc_lpa=20.0,
                        total_ctc_lpa=25.0,
                    ),
                    current_user=cand_user,
                    db=db,
                )
                self.assertEqual(created_cand.contributor_badge, "Anonymous Candidate")

                # 3. Rate limit max 2 per user per company -> 3rd attempt raises 429
                await create_company_insight(
                    company_id=comp_id,
                    payload=CompanyInsightCreate(
                        role_title="Staff Engineer",
                        experience_years=8,
                        location="Bengaluru",
                        interview_outcome="Salary Benchmark Only",
                        difficulty="Medium",
                        rounds_summary=[],
                        interview_tips="",
                        base_ctc_lpa=50.0,
                        total_ctc_lpa=65.0,
                    ),
                    current_user=cand_user,
                    db=db,
                )
                with self.assertRaises(HTTPException) as ctx_429:
                    await create_company_insight(
                        company_id=comp_id,
                        payload=CompanyInsightCreate(
                            role_title="Extra Role",
                            experience_years=3,
                            location="Pune",
                            interview_outcome="Salary Benchmark Only",
                            difficulty="Easy",
                            rounds_summary=[],
                            base_ctc_lpa=18.0,
                            total_ctc_lpa=20.0,
                        ),
                        current_user=cand_user,
                        db=db,
                    )
                self.assertEqual(ctx_429.exception.status_code, 429)

                # 4. Upvote toggle deduplication & summary median/min/max
                up1 = await toggle_insight_helpful(created_cand.id, current_user=emp_user, db=db)
                self.assertTrue(up1.upvoted_by_me)
                self.assertEqual(up1.helpful_count, 1)

                # Second click un-votes cleanly
                up2 = await toggle_insight_helpful(created_cand.id, current_user=emp_user, db=db)
                self.assertFalse(up2.upvoted_by_me)
                self.assertEqual(up2.helpful_count, 0)

                # Vote again to test sort="helpful"
                await toggle_insight_helpful(created_cand.id, current_user=emp_user, db=db)

                listed = await list_company_insights(
                    company_id=comp_id,
                    role=None,
                    min_exp=None,
                    sort="helpful",
                    current_user=emp_user,
                    db=db,
                )
                self.assertEqual(listed.summary.total_entries, 3)
                self.assertEqual(listed.summary.min_total_ctc_lpa, 25.0)
                self.assertEqual(listed.summary.median_total_ctc_lpa, 45.0)
                self.assertEqual(listed.summary.max_total_ctc_lpa, 65.0)
                self.assertEqual(listed.items[0].id, created_cand.id)
                self.assertTrue(listed.items[0].upvoted_by_me)
                self.assertIsInstance(listed.items[0], CompanyInsightOut)

                # Role + min_exp filter
                filtered = await list_company_insights(
                    company_id=comp_id,
                    role="Backend",
                    min_exp=4,
                    sort="recent",
                    current_user=None,
                    db=db,
                )
                self.assertEqual(len(filtered.items), 1)
                self.assertEqual(filtered.items[0].id, created_emp.id)

                # 5. Admin moderation delete
                del_res = await admin_delete_insight(created_cand.id, _admin=admin_user, db=db)
                self.assertEqual(del_res["status"], "deleted")

                after_del = await list_company_insights(
                    company_id=comp_id,
                    role=None,
                    min_exp=None,
                    sort="recent",
                    current_user=None,
                    db=db,
                )
                self.assertEqual(after_del.summary.total_entries, 2)
            finally:
                await db.execute(delete(CompanyInsightUpvote).where(CompanyInsightUpvote.user_id.in_([uid_emp, uid_cand])))
                await db.execute(delete(CompanyInsight).where(CompanyInsight.company_id == comp_id))
                await db.execute(delete(ReferrerVerification).where(ReferrerVerification.company_id == comp_id))
                await db.execute(delete(Company).where(Company.id == comp_id))
                await db.execute(delete(User).where(User.id.in_([uid_emp, uid_cand, uid_admin])))
                await db.commit()
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()
