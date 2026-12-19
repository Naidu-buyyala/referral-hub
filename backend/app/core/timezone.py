"""Timezone helpers guaranteeing Asia/Kolkata (IST) support on Windows & Linux."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    IST_ZONE: tzinfo = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    IST_ZONE = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    """Return current timezone-aware datetime in Asia/Kolkata (UTC+05:30)."""
    return datetime.now(IST_ZONE)


def today_ist() -> date:
    """Return current calendar date in Asia/Kolkata (IST)."""
    return now_ist().date()
