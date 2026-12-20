"""Date-range presets, anchored to a repository's latest commit rather than today."""

from __future__ import annotations

from datetime import date, timedelta

DEFAULT_RANGE = "90d"
RANGE_DAYS: dict[str, int | None] = {"14d": 14, "90d": 90, "1y": 365, "all": None}


def normalise_range_key(range_key: str | None) -> str:
    """Return a known key, falling back to the default."""
    return range_key if range_key in RANGE_DAYS else DEFAULT_RANGE


def resolve_range(
    range_key: str | None, anchor_date: date | None
) -> tuple[date | None, date | None]:
    """Return (since, until): since is inclusive, until exclusive, None means unbounded.

    `anchor_date` is the UTC date of the latest counted commit, or None when there is none.
    """
    days = RANGE_DAYS[normalise_range_key(range_key)]
    if days is None or anchor_date is None:
        return None, None
    return anchor_date - timedelta(days=days - 1), anchor_date + timedelta(days=1)
