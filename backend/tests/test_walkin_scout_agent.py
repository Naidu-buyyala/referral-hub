"""Unit tests for BaseScoutAgent & WalkinScoutAgent zero-fabrication validation."""
from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

import httpx

from app.agents.base_scout import BaseAutonomousScoutAgent, extract_domain
from app.agents.walkin_scout_agent import (
    WalkinExtractionSchema,
    WalkinScoutAgent,
    extract_walkins_from_full_body,
)


class WalkinScoutAgentTests(unittest.TestCase):
    def test_build_queries_respects_all_india_and_city_scope(self) -> None:
        agent = WalkinScoutAgent()
        all_q = agent.build_queries()
        self.assertGreaterEqual(len(all_q), 8)
        self.assertLessEqual(len(all_q), 10)
        self.assertTrue(any("Hyderabad" in reg for reg, _ in all_q))
        self.assertTrue(any("Bengaluru" in reg for reg, _ in all_q))

        hyd_q = agent.build_queries(city="Bangalore")
        self.assertEqual(len(hyd_q), 3)
        self.assertTrue(all("Bengaluru" in q for _, q in hyd_q))

    def test_two_tier_publishing_approved_vs_pending_review(self) -> None:
        ref_today = date(2026, 12, 16)

        full_venue_item = WalkinExtractionSchema(
            company_name="Wipro Limited",
            title="Senior Backend Engineer",
            walkin_date_iso="2026-12-20",
            walkin_time_slot="10:00 AM - 2:00 PM IST",
            walkin_venue="Wipro SEZ, Sarjapur Road, Bangalore",
            walkin_city="Bangalore",
            experience_text="2-5 years",
            source_url="https://www.linkedin.com/posts/wipro-walkin",
            raw_snippet="Wipro walk-in on 20 Dec 2026 at Sarjapur Road, Bangalore.",
        )
        res_full = WalkinScoutAgent.validate_extracted_walkin(
            full_venue_item, reference_date=ref_today
        )
        self.assertTrue(res_full.accepted)
        self.assertEqual(res_full.review_status, "approved")
        assert res_full.parsed_drive is not None
        self.assertEqual(res_full.parsed_drive.walkin_city, "Bengaluru")
        self.assertEqual(res_full.parsed_drive.min_experience_years, 5)  # Senior floor
        self.assertIsNone(res_full.parsed_drive.max_experience_years)

        short_venue_item = WalkinExtractionSchema(
            company_name="Infosys",
            title="Java Microservices Developer",
            walkin_date_iso="2026-12-20",
            walkin_venue="Baner, Pune",
            walkin_city="Pune",
            experience_text="3-6 years",
            raw_snippet="Infosys walk-in drive on 20 Dec 2026 in Baner, Pune.",
        )
        res_short = WalkinScoutAgent.validate_extracted_walkin(
            short_venue_item, reference_date=ref_today
        )
        self.assertTrue(res_short.accepted)
        self.assertEqual(res_short.review_status, "pending_review")
        assert res_short.parsed_drive is not None
        self.assertEqual(res_short.parsed_drive.min_experience_years, 3)

    def test_rejects_expired_placeholder_company_truncated_title_and_city_mismatch(self) -> None:
        ref_today = date(2026, 12, 16)

        # 1. Expired explicit date in snippet overrides LLM-supplied future date
        expired_item = WalkinExtractionSchema(
            company_name="Wipro",
            title="Technical Support Engineer",
            walkin_date_iso="2026-12-19",
            walkin_venue="Wipro Elcot SEZ, Coimbatore",
            walkin_city="Coimbatore",
            raw_snippet="Walk-in drive held on 12 December 2026 in Coimbatore.",
        )
        res_exp = WalkinScoutAgent.validate_extracted_walkin(
            expired_item, reference_date=ref_today
        )
        self.assertFalse(res_exp.accepted)
        self.assertEqual(res_exp.rejection_bucket, "expired")

        # 2. Placeholder company rejected
        bad_comp = WalkinExtractionSchema(
            company_name="Hiring Employer (Bengaluru)",
            title="Python Backend Developer",
            walkin_date_iso="2026-12-20",
            walkin_venue="Manyata Tech Park, Bengaluru",
            walkin_city="Bengaluru",
        )
        res_comp = WalkinScoutAgent.validate_extracted_walkin(
            bad_comp, reference_date=ref_today
        )
        self.assertFalse(res_comp.accepted)
        self.assertEqual(res_comp.rejection_bucket, "invalid")

        # 3. Truncated title rejected
        bad_title = WalkinExtractionSchema(
            company_name="Quest Global Ltd",
            title="s: Electrical Design Engineer",
            walkin_date_iso="2026-12-20",
            walkin_venue="Quest Global Ltd, Tower B, Chennai",
            walkin_city="Chennai",
        )
        res_title = WalkinScoutAgent.validate_extracted_walkin(
            bad_title, reference_date=ref_today
        )
        self.assertFalse(res_title.accepted)

        # 4. City-to-venue mismatch rejected
        mismatch = WalkinExtractionSchema(
            company_name="Quest Global Ltd",
            title="Electrical Design Engineer",
            walkin_date_iso="2026-12-20",
            walkin_venue="Quest Global Ltd, 4th Floor, Tower B, Chennai",
            walkin_city="Hyderabad",
        )
        res_mm = WalkinScoutAgent.validate_extracted_walkin(
            mismatch, reference_date=ref_today
        )
        self.assertFalse(res_mm.accepted)
        self.assertIn("does not match venue city", res_mm.rejection_reason or "")


class AdaptiveFetcherAndNextDataTests(unittest.IsolatedAsyncioTestCase):
    async def test_adaptive_fetch_tier1_and_apna_next_data_and_challenge_escalation(self) -> None:
        sample_next = {
            "props": {
                "pageProps": {
                    "jobs": [
                        {
                            "title": "Backend Walk-in Drive",
                            "company_name": "Razorpay",
                            "address": "Koramangala, Bengaluru",
                            "description": "Walk-in Interview on 20 December 2026 in Bengaluru.",
                            "url": "https://apna.co/jobs/123",
                        }
                    ]
                }
            }
        }
        import json

        html_ok = (
            "<html><body>"
            + ("Verified Walk-in Hiring Drive details at Koramangala Bengaluru. " * 12)
            + f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(sample_next)}</script>'
            + "</body></html>"
        )
        html_cf = "<html><body><div>Verify you are human cf-turnstile</div></body></html>"

        def handler(request: httpx.Request) -> httpx.Response:
            if "apna.co" in str(request.url):
                return httpx.Response(200, text=html_ok)
            return httpx.Response(403, text=html_cf)

        agent = WalkinScoutAgent()
        self.assertIsInstance(agent, BaseAutonomousScoutAgent)
        self.assertEqual(extract_domain("https://www.apna.co/jobs"), "apna.co")

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            ok_res = await agent.adaptive_fetch_url(client, "https://apna.co/jobs")
            self.assertEqual(ok_res.tier_used, "tier1_httpx")
            self.assertEqual(ok_res.status, "active")
            self.assertIsNotNone(ok_res.next_data_json)

            extracted = agent._extract_apna_next_data_items(ok_res.next_data_json, ok_res.url)
            self.assertEqual(len(extracted), 1)
            self.assertEqual(extracted[0]["company_hint"], "Razorpay")

            cf_res = await agent.adaptive_fetch_url(client, "https://in.indeed.com/jobs")
            self.assertEqual(cf_res.tier_used, "tier3_grounded_fallback")
            self.assertEqual(cf_res.status, "blocked")

    async def test_deep_linkedin_pagination_and_full_description_body(self) -> None:
        # Page start=0 returns 6 cards (triggers next page start=25); start=25 returns 1 card (early stop).
        page0_lis = "\n".join(
            f"""
            <li>
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/software-engineer-{1000001 + i}"></a>
              <h3 class="base-search-card__title">Software Engineer</h3>
              <h4 class="base-search-card__subtitle">Infosys BPM</h4>
              <time datetime="2026-12-15">2026-12-15</time>
            </li>
            """
            for i in range(6)
        )
        page25_lis = """
            <li>
              <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/qa-analyst-2000009"></a>
              <h3 class="base-search-card__title">QA Analyst</h3>
              <h4 class="base-search-card__subtitle">Wipro</h4>
              <time datetime="2026-12-15">2026-12-15</time>
            </li>
        """
        detail_walkin_html = """
            <div class="topcard__flavor--bullet">Hyderabad, Telangana, India</div>
            <div class="show-more-less-html__markup">
              Mega Walk-in Drive on 22 December 2026!
              Time: 10:00 AM - 2:00 PM IST
              Venue: Wipro Campus, Gachibowli, Hyderabad.
              Experience: 3-6 years in Selenium Automation.
            </div>
        """
        detail_non_walkin_html = """
            <div class="topcard__flavor--bullet">Hyderabad, Telangana, India</div>
            <div class="show-more-less-html__markup">
              Standard hiring process via online coding assessment only.
            </div>
        """

        requested_starts: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            if "seeMoreJobPostings/search" in u:
                requested_starts.append(request.url.params.get("start", ""))
                if request.url.params.get("start") == "0":
                    return httpx.Response(200, text=f"<ul>{page0_lis}</ul>")
                if request.url.params.get("start") == "25":
                    return httpx.Response(200, text=f"<ul>{page25_lis}</ul>")
                return httpx.Response(200, text="<ul></ul>")
            if "jobPosting/2000009" in u:
                return httpx.Response(200, text=detail_walkin_html)
            return httpx.Response(200, text=detail_non_walkin_html)

        agent = WalkinScoutAgent()
        agent.mark_queued("Hyderabad")
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            items = await agent._fetch_linkedin_guest_walkins(
                client,
                cities=["Hyderabad"],
                jitter_range=(0.0, 0.0),
                keywords=("Walk In",),
                offsets=(0, 25, 50),
            )

        # Should paginate start=0 -> start=25 and stop early before start=50 (<5 cards on start=25)
        self.assertEqual(requested_starts, ["0", "25"])
        self.assertEqual(agent.get_status()["pages_paginated"], 2)
        self.assertEqual(agent.get_status()["full_descriptions_read"], 7)
        # Only job 2000009 has walk-in indicator inside the full description body
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["company_hint"], "Wipro")
        self.assertIn("22 December 2026", items[0]["text"])

    async def test_serper_multipage_no_intitle_and_full_body_fetch(self) -> None:
        import json

        captured_payloads: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            u = str(request.url)
            if "google.serper.dev/search" in u:
                payload = json.loads(request.content.decode("utf-8"))
                captured_payloads.append(payload)
                page_num = payload.get("page", 1)
                if page_num == 1:
                    organic = [
                        {
                            "title": f"Software Engineer #{i}",
                            "snippet": "Apply now for engineering roles.",
                            "link": f"https://careers.example{i}.com/drive",
                            "date": "2026-12-15",
                        }
                        for i in range(10)
                    ]
                    return httpx.Response(200, json={"organic": organic})
                if page_num == 2:
                    return httpx.Response(
                        200,
                        json={
                            "organic": [
                                {
                                    "title": "Backend Engineer Walk-in",
                                    "snippet": "Hiring in Pune",
                                    "link": "https://careers.acme.com/pune-drive",
                                    "date": "2026-12-15",
                                }
                            ]
                        },
                    )
                return httpx.Response(200, json={"organic": []})

            # Full page body contains explicit venue & upcoming walk-in date
            html = (
                "<html><body>"
                + ("<p>Acme Corp Direct Walk-in Interview on 23 December 2026. "
                   "Venue: Acme Tower, Hinjewadi Phase 2, Pune. Timing: 10:00 AM - 3:00 PM IST.</p>" * 4)
                + "</body></html>"
            )
            return httpx.Response(200, text=html)

        agent = WalkinScoutAgent()
        agent.mark_queued("Pune")

        class _FakeSettings:
            serper_api_key = "test-serper-key"
            gemini_api_key = ""
            gemini_model = "gemini-3.5-flash-lite"

        transport = httpx.MockTransport(handler)
        with patch("app.agents.walkin_scout_agent.get_settings", return_value=_FakeSettings()):
            async with httpx.AsyncClient(transport=transport) as client:
                results = await agent._fetch_serper_full_body_matrix(
                    client, cities=["Pune"], max_pages=3
                )

        self.assertGreaterEqual(len(captured_payloads), 2)
        for p in captured_payloads:
            self.assertNotIn("intitle:", str(p.get("q", "")).lower())
            self.assertEqual(p.get("num"), 30)
        self.assertTrue(any(p.get("page") == 2 for p in captured_payloads))
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("Hinjewadi Phase 2, Pune", results[0]["text"])


class FullBodyMultiRoleAndWeekdayTests(unittest.TestCase):
    def test_multi_role_post_splitting_single_minimum_experience(self) -> None:
        ref_today = date(2026, 12, 16)
        raw_item = {
            "url": "https://www.linkedin.com/posts/quest-walkin",
            "published_at": "2026-12-15",
            "domain": "linkedin.com",
            "text": (
                "Company: Quest Global Ltd\n"
                "Mega Walk-in Interview Drive on 20 December 2026\n"
                "Venue: Quest Global Campus, Manyata Tech Park, Bengaluru\n"
                "Time: 9:30 AM - 2:00 PM IST\n"
                "Openings:\n"
                "1. Mechanical Designer (5-10 yrs)\n"
                "2. Electrical Engineer (7-12 yrs)\n"
                "Documents Required:\n"
                "- Updated Resume\n"
                "- Government Photo ID\n"
            ),
        }

        items, extra_cnt = extract_walkins_from_full_body(raw_item, reference_date=ref_today)
        self.assertEqual(len(items), 2)
        self.assertEqual(extra_cnt, 1)

        decisions = [
            WalkinScoutAgent.validate_extracted_walkin(it, reference_date=ref_today)
            for it in items
        ]
        self.assertTrue(all(d.accepted and d.parsed_drive is not None for d in decisions))
        assert decisions[0].parsed_drive is not None and decisions[1].parsed_drive is not None

        self.assertEqual(decisions[0].parsed_drive.title, "Mechanical Designer")
        self.assertEqual(decisions[0].parsed_drive.min_experience_years, 5)
        self.assertIsNone(decisions[0].parsed_drive.max_experience_years)

        self.assertEqual(decisions[1].parsed_drive.title, "Electrical Engineer")
        self.assertEqual(decisions[1].parsed_drive.min_experience_years, 7)
        self.assertIsNone(decisions[1].parsed_drive.max_experience_years)

    def test_ongoing_weekday_walkin_requires_verified_7_day_post_date(self) -> None:
        ref_today = date(2026, 12, 16)  # Wednesday
        base_text = (
            "Company: Tech Mahindra\n"
            "Role: Customer Support Associate\n"
            "Walk-in Interview Mon - Fri, 10:00 AM - 3:00 PM IST\n"
            "Venue: Tech Mahindra SEZ, Madhapur, Hyderabad\n"
        )

        # Fresh post (2 days old) -> accepted with upcoming IST business day
        fresh_items, _ = extract_walkins_from_full_body(
            {"text": base_text, "published_at": "2026-12-14", "url": "https://naukri.com/job/1"},
            reference_date=ref_today,
        )
        self.assertEqual(len(fresh_items), 1)
        res_fresh = WalkinScoutAgent.validate_extracted_walkin(fresh_items[0], reference_date=ref_today)
        self.assertTrue(res_fresh.accepted)
        assert res_fresh.parsed_drive is not None
        self.assertGreaterEqual(res_fresh.parsed_drive.walkin_date, ref_today)

        # Stale post (15 days old) -> rejected (no fabricated date)
        stale_items, _ = extract_walkins_from_full_body(
            {"text": base_text, "published_at": "2026-12-01", "url": "https://naukri.com/job/2"},
            reference_date=ref_today,
        )
        res_stale = WalkinScoutAgent.validate_extracted_walkin(stale_items[0], reference_date=ref_today)
        self.assertFalse(res_stale.accepted)
        self.assertEqual(res_stale.rejection_bucket, "expired")

        # Missing published_at -> rejected (no fabricated date)
        nodate_items, _ = extract_walkins_from_full_body(
            {"text": base_text, "published_at": None, "url": "https://naukri.com/job/3"},
            reference_date=ref_today,
        )
        res_nodate = WalkinScoutAgent.validate_extracted_walkin(nodate_items[0], reference_date=ref_today)
        self.assertFalse(res_nodate.accepted)
        self.assertEqual(res_nodate.rejection_bucket, "expired")


if __name__ == "__main__":
    unittest.main()
