"""
backend/date_ranges.py

One date range, resolved once, applied to both Search Console and GA4.

The two APIs do not have the same idea of "now", which is the single most common
cause of a client asking why two reports disagree:

  Search Console  finalises data about 2 to 3 days back
  GA4             today is always partial, so we end yesterday

So each preset resolves to a shared logical range, and each API then gets a
clamped version of it. The clamping is reported in the output so the report can
state the exact window that was queried rather than the one that was requested.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

# Reporting lag, in days back from today, for the latest reliable data point.
GSC_LAG_DAYS = 3
GA4_LAG_DAYS = 1

# Hard floors imposed by the APIs themselves.
GSC_MAX_HISTORY_DAYS = 16 * 30      # roughly 16 months
GA4_MIN_DATE = date(2020, 10, 14)   # GA4 did not exist before this

PRESETS = [
    "Last 7 Days",
    "Last 28 Days",
    "Last 30 Days",
    "Last 90 Days",
    "Last 6 Months",
    "Last 12 Months",
    "Year to Date (YTD)",
    "Previous Month",
    "Previous 3 Months",
    "Previous Year",
    "Custom Range",
]

DEFAULT_PRESET = "Last 28 Days"


def _months_back(anchor: date, months: int) -> date:
    y, m = anchor.year, anchor.month - months
    while m <= 0:
        m += 12
        y -= 1
    day = min(anchor.day, [31, 29 if y % 4 == 0 and (y % 100 != 0 or y % 400 == 0) else 28,
                           31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
    return date(y, m, day)


def resolve(preset: str, custom_start: date | None = None,
            custom_end: date | None = None, today: date | None = None) -> dict[str, Any]:
    """
    Turn a preset into a concrete range. Returns start, end, preset and a list of
    human-readable notes describing any adjustment that was applied.
    """
    today = today or date.today()
    notes: list[str] = []

    # The newest point either API can honestly report.
    latest = today - timedelta(days=GA4_LAG_DAYS)

    if preset == "Custom Range":
        if not custom_start or not custom_end:
            raise ValueError("Custom Range needs both a start and an end date.")
        if custom_end < custom_start:
            raise ValueError("End date must be on or after the start date.")
        start, end = custom_start, custom_end

    elif preset == "Year to Date (YTD)":
        start, end = date(today.year, 1, 1), latest

    elif preset == "Previous Month":
        first_this = date(today.year, today.month, 1)
        end = first_this - timedelta(days=1)
        start = date(end.year, end.month, 1)

    elif preset == "Previous 3 Months":
        first_this = date(today.year, today.month, 1)
        end = first_this - timedelta(days=1)
        start = _months_back(date(end.year, end.month, 1), 2)

    elif preset == "Previous Year":
        start, end = date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)

    elif preset == "Last 6 Months":
        end = latest
        start = _months_back(end, 6) + timedelta(days=1)

    elif preset == "Last 12 Months":
        end = latest
        start = _months_back(end, 12) + timedelta(days=1)

    else:
        days = {"Last 7 Days": 7, "Last 28 Days": 28,
                "Last 30 Days": 30, "Last 90 Days": 90}.get(preset)
        if days is None:
            raise ValueError(f"Unknown preset: {preset}")
        end = latest
        start = end - timedelta(days=days - 1)

    if end > latest:
        notes.append(f"End date pulled back to {latest} because neither API has data past that point.")
        end = latest
    if start > end:
        raise ValueError("The requested range resolves to zero days.")

    oldest_gsc = today - timedelta(days=GSC_MAX_HISTORY_DAYS)
    if start < oldest_gsc:
        notes.append(f"Search Console retains about 16 months, so its window starts {oldest_gsc}.")
    if start < GA4_MIN_DATE:
        notes.append(f"GA4 has no data before {GA4_MIN_DATE}.")

    total_days = (end - start).days + 1

    return {
        "preset": preset,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "days": total_days,
        "notes": notes,
        # Comparison window of equal length, immediately preceding.
        "previous_start": (start - timedelta(days=total_days)).isoformat(),
        "previous_end": (start - timedelta(days=1)).isoformat(),
    }


def for_gsc(rng: dict[str, Any], today: date | None = None) -> tuple[str, str]:
    """Clamp the shared range to what Search Console can actually answer."""
    today = today or date.today()
    start = date.fromisoformat(rng["start_date"])
    end = min(date.fromisoformat(rng["end_date"]), today - timedelta(days=GSC_LAG_DAYS))
    start = max(start, today - timedelta(days=GSC_MAX_HISTORY_DAYS))
    if end < start:
        end = start
    return start.isoformat(), end.isoformat()


def for_ga4(rng: dict[str, Any], today: date | None = None) -> tuple[str, str]:
    """Clamp the shared range to what GA4 can actually answer."""
    today = today or date.today()
    start = max(date.fromisoformat(rng["start_date"]), GA4_MIN_DATE)
    end = min(date.fromisoformat(rng["end_date"]), today - timedelta(days=GA4_LAG_DAYS))
    if end < start:
        end = start
    return start.isoformat(), end.isoformat()


def previous_for(start: str, end: str) -> tuple[str, str]:
    """Equal-length window immediately before the given one."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    length = (e - s).days + 1
    return (s - timedelta(days=length)).isoformat(), (s - timedelta(days=1)).isoformat()


def describe(rng: dict[str, Any]) -> str:
    base = f"{rng['preset']}: {rng['start_date']} to {rng['end_date']} ({rng['days']} days)"
    return base + ("  |  " + "  ".join(rng["notes"]) if rng["notes"] else "")
