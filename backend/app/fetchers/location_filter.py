from __future__ import annotations

import re

INDIA_CITY_TOKENS: tuple[str, ...] = (
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "poona",
    "chennai",
    "madras",
    "gurugram",
    "gurgaon",
    "noida",
    "delhi",
    "ncr",
    "mumbai",
    "bombay",
    "kolkata",
    "calcutta",
    "ahmedabad",
    "kochi",
    "cochin",
    "thiruvananthapuram",
    "trivandrum",
    "chandigarh",
    "jaipur",
    "indore",
    "coimbatore",
    "mysore",
    "mysuru",
    "bhubaneswar",
    "nagpur",
    "karnataka",
    "telangana",
    "maharashtra",
    "tamil nadu",
    "andhra pradesh",
    "haryana",
    "uttar pradesh",
    "west bengal",
    "gujarat",
    "kerala",
    "rajasthan",
    "madhya pradesh",
    "odisha",
    "punjab",
)

_NON_INDIA_FALSE_POSITIVES: tuple[str, ...] = (
    "indiana",
    "indianapolis",
    "us - in",
    "us-in",
    "indonesia",
    "united states",
    ", us",
    ", usa",
    "u.s.",
    "united kingdom",
    "uk -",
    "england",
    "scotland",
    "wales",
    "london",
    "austin",
    "new york",
    "san francisco",
    "salt lake city",
    "germany",
    "berlin",
    "munich",
    "canada",
    "toronto",
    "australia",
    "sydney",
    "melbourne",
    "new zealand",
    "ireland",
    "dublin",
    "singapore",
    "japan",
    "tokyo",
    "france",
    "paris",
    "netherlands",
    "amsterdam",
    "spain",
    "madrid",
    "portugal",
    "lisbon",
    "italy",
    "switzerland",
    "zurich",
    "brazil",
    "mexico",
    "poland",
    "warsaw",
    "krakow",
    "prague",
    "philippines",
    "manila",
    "hong kong",
    "seoul",
    "taipei",
    "beijing",
    "shanghai",
    "dubai",
    "uae",
)

# Case-sensitive on purpose so lowercase "in" in "Henley-in-Arden" or "In-Office" never matches India.
_INDIA_CODE_RE = re.compile(
    r"(?:^|[\s,(\-/])(?:IN|IND)(?:$|[\s,)\-/])|(?:^|[\s,(\-/])IN\s*-"
)
_INDIA_CITY_WORD_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(c) for c in INDIA_CITY_TOKENS) + r")\b",
    re.IGNORECASE,
)
_REMOTE_ANY_RE = re.compile(
    r"\bremote\b.*\b(?:india|apac|anywhere|global|worldwide|asia)\b|\b(?:india|apac|anywhere|global)\b.*\bremote\b",
    re.IGNORECASE,
)


def is_india_or_india_remote(location_text: str | None) -> bool:
    """Strict India location filter applied across every ATS adapter & AI scout.

    Accepts Indian cities, states, `IN`/`IND`/`IN-`/`IN -` markers, or Remote roles
    scoped to India / APAC / Anywhere while rejecting US/EU-only false positives such
    as Indiana or Indianapolis.
    """
    if not location_text:
        return False

    text = location_text.strip()
    low = text.lower()
    if not low:
        return False

    if low in ("in-office", "in office", "onsite", "on-site", "hybrid"):
        return False

    # Check explicit India / Indian city / state mentions first
    has_india_city = bool(_INDIA_CITY_WORD_RE.search(low))
    has_india_code = (
        bool(_INDIA_CODE_RE.search(text))
        and "indianapolis" not in low
        and "indiana" not in low
        and "indonesia" not in low
        and "us - in" not in low
        and "us-in" not in low
        and not re.search(r"\buk\b", low)
    )

    if _REMOTE_ANY_RE.search(low):
        return True

    if has_india_city or has_india_code:
        # Reject single-country false positives where "India" isn't actually present
        if any(fp in low for fp in ("indiana", "indianapolis", "indonesia")) and not re.search(
            r"\b(?:india|bengaluru|bangalore|hyderabad|pune|chennai|gurugram|gurgaon|noida|mumbai|delhi|ncr|kolkata|kochi|cochin)\b",
            low,
        ):
            return False
        # If text explicitly mentions US/EU and has no Indian city/India token, reject
        if any(fp in low for fp in _NON_INDIA_FALSE_POSITIVES) and not has_india_city:
            return False
        return True

    return False


def is_india_location(loc_str: str | None) -> bool:
    """Match India locations case-insensitively across cities, states, and country codes."""
    return is_india_or_india_remote(loc_str)
