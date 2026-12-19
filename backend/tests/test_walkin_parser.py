"""Regression tests for ReferHub walk-in date, time, venue, POC, and experience parsing."""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from app.core.timezone import IST_ZONE
from app.fetchers.walkin_parser import (
    extract_explicit_dates_from_text,
    extract_walkin_details,
    parse_walkin_date_value,
)
from app.fetchers.walkin_scout import (
    DEFAULT_TIME_SLOT,
    FALLBACK_PHYSICAL_VENUE,
    _build_parsed_drive,
    extract_cities_from_venue,
    is_valid_walkin_company,
    is_valid_walkin_drive,
    is_valid_walkin_title,
    resolve_relative_walkin_date,
)

GRANULES_EXPIRED_POST = """Granules India Limited — Walk-in Drive for QA / QC Executives
📅 Date: 7th August 2026 (Friday)
🕙 Time: 10:00 AM – 12:00 PM
📍 Location: Granules India Limited, Gagillapur, Hyderabad
💼 Experience: 2–6 Years
📞 For Queries: +91 9876543210 | hr@granulesindia.com
"""


class WalkinParserRegressionTests(unittest.TestCase):
    def test_granules_expired_post_extracts_exact_fields_and_rejects_past_date(self) -> None:
        ref_today = date(2026, 12, 16)

        details = extract_walkin_details(
            title="Walk-in Drive at Granules India Limited",
            description=GRANULES_EXPIRED_POST,
            explicit_is_walkin=True,
        )
        self.assertTrue(details.is_walkin)
        self.assertEqual(details.walkin_date, date(2026, 8, 7))
        self.assertEqual(details.walkin_time_slot, "10:00 AM – 12:00 PM")
        self.assertEqual(details.walkin_venue, "Granules India Limited, Gagillapur, Hyderabad")
        self.assertIsNotNone(details.walkin_poc_details)
        self.assertIn("9876543210", details.walkin_poc_details or "")

        resolved_date, explicitly_expired = resolve_relative_walkin_date(
            GRANULES_EXPIRED_POST,
            allow_default_fallback=True,
            reference_date=ref_today,
        )
        self.assertIsNone(resolved_date)
        self.assertTrue(explicitly_expired)

        parsed, build_expired = _build_parsed_drive(
            text=GRANULES_EXPIRED_POST,
            source_post_url="https://www.linkedin.com/posts/granules-walkin",
            ai_out=None,
            allow_rolling_fallback=True,
            allow_office_fallback=True,
            reference_date=ref_today,
        )
        self.assertTrue(build_expired)
        self.assertIsNone(parsed.walkin_date)
        self.assertEqual(parsed.walkin_time_slot, "10:00 AM – 12:00 PM")
        self.assertNotEqual(parsed.walkin_time_slot, DEFAULT_TIME_SLOT)
        self.assertEqual(parsed.walkin_venue, "Granules India Limited, Gagillapur, Hyderabad")
        self.assertNotEqual(parsed.walkin_venue, FALLBACK_PHYSICAL_VENUE)
        self.assertEqual(parsed.min_experience_years, 2)
        self.assertIsNone(parsed.max_experience_years)
        self.assertEqual(parsed.experience_label, "2+ yrs")
        self.assertIn("hr@granulesindia.com", parsed.walkin_poc_details or "")

        valid, reasons = is_valid_walkin_drive(
            title=parsed.title,
            raw_text=GRANULES_EXPIRED_POST,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_date=parsed.walkin_date,
            reference_date=ref_today,
        )
        self.assertFalse(valid)
        self.assertTrue(reasons)

    def test_multiday_range_uses_end_date(self) -> None:
        post = (
            "Mega Walk-in Hiring Drive on 7th & 8th Dec 2026\n"
            "Time: 09:30 AM - 02:30 PM\n"
            "Venue: RMZ Ecospace, Bellandur, Bengaluru\n"
        )
        self.assertEqual(parse_walkin_date_value("7th & 8th Dec 2026"), date(2026, 12, 8))
        self.assertEqual(extract_explicit_dates_from_text(post), [date(2026, 12, 8)])

        resolved, expired = resolve_relative_walkin_date(
            post,
            reference_date=date(2026, 12, 5),
        )
        self.assertFalse(expired)
        self.assertEqual(resolved, date(2026, 12, 8))

        # Both 7th and 8th Dec are expired by 16th Dec 2026
        resolved_late, expired_late = resolve_relative_walkin_date(
            post,
            reference_date=date(2026, 12, 16),
        )
        self.assertIsNone(resolved_late)
        self.assertTrue(expired_late)

    def test_indian_date_formats_dd_mm_yyyy_priority(self) -> None:
        for raw in (
            "7th August 2026",
            "7th August 2026 (Friday)",
            "07 Aug 2026",
            "Aug 7, 2026",
            "07/08/2026",
            "07-08-2026",
        ):
            with self.subTest(raw=raw):
                self.assertEqual(parse_walkin_date_value(raw), date(2026, 8, 7))

    def test_undated_post_without_relative_keywords_does_not_invent_tomorrow(self) -> None:
        undated = (
            "Walk-in Interview for Backend Engineers\n"
            "Location: Manyata Tech Park, Bengaluru\n"
            "Experience: 3-5 Years\n"
        )
        resolved, expired = resolve_relative_walkin_date(
            undated,
            allow_default_fallback=True,
            reference_date=date(2026, 12, 16),
        )
        self.assertIsNone(resolved)
        self.assertFalse(expired)

    def test_relative_wording_resolves_only_with_fresh_post_timestamp(self) -> None:
        ref_wed = date(2026, 12, 16)  # Wednesday
        fresh_ts = datetime(2026, 12, 16, 10, 0, tzinfo=IST_ZONE)
        stale_ts = datetime(2026, 12, 10, 10, 0, tzinfo=IST_ZONE)

        # Without a verified <=48h timestamp, relative wording MUST NOT fabricate a date.
        d_unverified, exp_unverified = resolve_relative_walkin_date(
            "Walk-in Drive Tomorrow at 10 AM in Pune",
            reference_date=ref_wed,
        )
        self.assertIsNone(d_unverified)
        self.assertFalse(exp_unverified)

        # With a >48h stale timestamp, relative wording MUST NOT fabricate a date.
        d_stale, exp_stale = resolve_relative_walkin_date(
            "Walk-in Hiring Drive This Saturday in Hyderabad",
            reference_date=ref_wed,
            post_published_at=stale_ts,
        )
        self.assertIsNone(d_stale)
        self.assertFalse(exp_stale)

        # With a verified <=48h timestamp, Tomorrow and This Saturday resolve in IST.
        d_tom, exp_tom = resolve_relative_walkin_date(
            "Walk-in Drive Tomorrow at 10 AM in Pune",
            reference_date=ref_wed,
            post_published_at=fresh_ts,
        )
        self.assertFalse(exp_tom)
        self.assertEqual(d_tom, date(2026, 12, 17))

        d_sat, exp_sat = resolve_relative_walkin_date(
            "Walk-in Hiring Drive This Saturday in Hyderabad",
            reference_date=ref_wed,
            post_published_at=fresh_ts,
        )
        self.assertFalse(exp_sat)
        self.assertEqual(d_sat, date(2026, 12, 19))

        # Generic rolling/bare-weekday phrasing does not fabricate dates under strict mode.
        d_mf, exp_mf = resolve_relative_walkin_date(
            "Walk-in Interview Monday to Friday in Chennai",
            reference_date=ref_wed,
            post_published_at=fresh_ts,
        )
        self.assertIsNone(d_mf)
        self.assertFalse(exp_mf)

    def test_wipro_coimbatore_dec_12_expired_is_rejected_not_shifted_to_dec_19(self) -> None:
        wipro_post = (
            "Wipro Walk-in Drive in Coimbatore!\n"
            "Role: Technical Support Engineer\n"
            "Date: Saturday, 12 December 2026\n"
            "Time: From 9:30 AM IST\n"
            "Venue: Wipro Ltd, Elcot SEZ, Vilankurichi Road, Coimbatore\n"
            "Experience: 1-3 Years\n"
        )
        ref_today = date(2026, 12, 16)
        self.assertEqual(parse_walkin_date_value("12 December 2026"), date(2026, 12, 12))

        parsed, explicitly_expired = _build_parsed_drive(
            text=wipro_post,
            source_post_url="https://careers.wipro.com/walkin/12",
            ai_out=None,
            allow_rolling_fallback=True,
            allow_office_fallback=False,
            city_hint="Bengaluru",  # search query city hint must be ignored
            reference_date=ref_today,
        )
        self.assertTrue(explicitly_expired)
        self.assertIsNone(parsed.walkin_date)
        self.assertEqual(parsed.walkin_time_slot, "From 9:30 AM IST")
        self.assertEqual(parsed.walkin_city, "Coimbatore")
        self.assertEqual(parsed.min_experience_years, 1)
        self.assertIsNone(parsed.max_experience_years)
        self.assertEqual(parsed.experience_label, "1+ yrs")

        valid, reasons = is_valid_walkin_drive(
            title=parsed.title,
            raw_text=wipro_post,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_date=parsed.walkin_date,
            company_name=parsed.company_name,
            reference_date=ref_today,
        )
        self.assertFalse(valid)
        self.assertTrue(any("between today" in r.lower() for r in reasons))

    def test_rejects_truncated_title_placeholder_company_and_city_mismatch(self) -> None:
        snippet = (
            "s: Electrical Design Engineer\n"
            "Date: 20 December 2026\n"
            "Time: From 9:30 AM IST\n"
            "Interview Venue: Quest Global Ltd, 4th Floor, Tower B, Chennai\n"
        )
        self.assertFalse(is_valid_walkin_title("s: Electrical Design Engineer")[0])
        self.assertFalse(is_valid_walkin_title("Prior Authorization WALKIN Experience:")[0])
        self.assertFalse(is_valid_walkin_company("Hiring Employer (Hyderabad)")[0])
        self.assertFalse(is_valid_walkin_company("Unknown")[0])

        # City mismatch: Hyderabad badge on Chennai venue MUST fail Gate 4
        valid_mismatch, mismatch_reasons = is_valid_walkin_drive(
            title="Electrical Design Engineer",
            raw_text=snippet,
            walkin_venue="Quest Global Ltd, 4th Floor, Tower B, Chennai",
            walkin_city="Hyderabad",
            walkin_date=date(2026, 12, 20),
            company_name="Quest Global Ltd",
            reference_date=date(2026, 12, 16),
        )
        self.assertFalse(valid_mismatch)
        self.assertTrue(any("contradicts" in r.lower() for r in mismatch_reasons))

        # Truncated title snippet passed as title_hint MUST fail Gate 2
        parsed, _ = _build_parsed_drive(
            text=snippet,
            source_post_url=None,
            ai_out=None,
            allow_rolling_fallback=False,
            title_hint="s: Electrical Design Engineer...",
            city_hint="Hyderabad",
            reference_date=date(2026, 12, 16),
        )
        self.assertEqual(parsed.walkin_city, "Chennai")
        self.assertEqual(extract_cities_from_venue(parsed.walkin_venue), ["Chennai"])
        valid_parsed, _ = is_valid_walkin_drive(
            title=parsed.title,
            raw_text=snippet,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_date=parsed.walkin_date,
            company_name=parsed.company_name,
            reference_date=date(2026, 12, 16),
        )
        self.assertFalse(valid_parsed)

    def test_valid_upcoming_physical_drive_passes_all_five_gates(self) -> None:
        valid_post = (
            "Wipro Limited Walk-in Drive\n"
            "Role: Backend Engineer\n"
            "Date: 20 December 2026\n"
            "Time: From 9:30 AM IST\n"
            "Venue: Wipro SEZ, Sarjapur Road, Bengaluru\n"
            "Experience: 2–5 Years\n"
        )
        ref_today = date(2026, 12, 16)
        parsed, expired = _build_parsed_drive(
            text=valid_post,
            source_post_url="https://careers.wipro.com/walkin/20",
            ai_out=None,
            allow_rolling_fallback=False,
            city_hint="Hyderabad",  # must be ignored in favor of Bengaluru in venue
            reference_date=ref_today,
        )
        self.assertFalse(expired)
        self.assertEqual(parsed.walkin_date, date(2026, 12, 20))
        self.assertEqual(parsed.walkin_city, "Bengaluru")
        self.assertEqual(parsed.walkin_time_slot, "From 9:30 AM IST")
        self.assertEqual(parsed.min_experience_years, 2)
        self.assertIsNone(parsed.max_experience_years)

        valid, reasons = is_valid_walkin_drive(
            title=parsed.title,
            raw_text=valid_post,
            walkin_venue=parsed.walkin_venue,
            walkin_city=parsed.walkin_city,
            walkin_date=parsed.walkin_date,
            company_name=parsed.company_name,
            reference_date=ref_today,
        )
        self.assertTrue(valid, f"Expected valid walk-in, got reasons: {reasons}")


if __name__ == "__main__":
    unittest.main()
