"""The activity grid: a row per person, a column per day, a circle per commit."""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta

from eng_insights.reports import queries
from eng_insights.reports.types import ActivityFilter, CommitImpact

SPANS = (14, 28, 90)
MIN_DIAMETER, MAX_DIAMETER = 6, 36
# Impact drawn at MAX_DIAMETER. Fixed, so circles compare across dates and repositories.
FULL_IMPACT = 100


@dataclass(frozen=True)
class Row:
    engineer_id: int
    name: str
    commits: int
    repos: int
    days: list[list[CommitImpact]]  # aligned with Grid.days


@dataclass(frozen=True)
class Grid:
    span: int
    days: list[date]
    rows: list[Row]
    earlier: date | None  # last day of the previous window, if it can hold commits
    later: date | None
    estimated: frozenset[int]  # repositories with commits stored before edits were measured


def diameter(impact: float) -> int:
    """Circle size in pixels. Area, not width, is proportional to impact."""
    size = MAX_DIAMETER * math.sqrt(impact / FULL_IMPACT)
    return round(max(MIN_DIAMETER, min(size, MAX_DIAMETER)))


def commit_url(repo_url: str, sha: str) -> str | None:
    if not repo_url.startswith("https://github.com/"):
        return None
    return f"{repo_url.removesuffix('.git')}/commit/{sha}"


def _parse_day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def build_grid(
    conn: sqlite3.Connection, flt: ActivityFilter, span: str | None = None, end: str | None = None
) -> Grid | None:
    """None when there is nothing to count. Unusable values fall back to the latest two weeks.

    `span` and `end` choose the dates; any dates in `flt` are ignored.
    """
    everything = replace(flt, since=None, until=None)
    total = queries.repo_overview(conn, everything)
    if not total.commits:
        return None
    first, anchor = (date.fromisoformat(d[:10]) for d in (total.first_commit, total.last_commit))
    days = int(span) if span in map(str, SPANS) else SPANS[0]
    last_day = max(first, min(_parse_day(end) or anchor, anchor))
    since = last_day - timedelta(days=days - 1)
    columns = [since + timedelta(days=n) for n in range(days)]

    found = queries.commit_impacts(
        conn, replace(everything, since=since, until=last_day + timedelta(days=1))
    )
    # A fork holds the same commits as its source; show each one once.
    commits = list({item.commit.sha: item for item in reversed(found)}.values())[::-1]
    people: dict[int, list[CommitImpact]] = defaultdict(list)
    for item in commits:
        people[item.commit.engineer_id].append(item)
    rows = []
    for engineer_id, own in people.items():
        cells: list[list[CommitImpact]] = [[] for _ in columns]
        for item in own:
            cells[(date.fromisoformat(item.commit.authored_at[:10]) - since).days].append(item)
        repos = len({item.repo_id for item in own})
        rows.append(Row(engineer_id, own[0].commit.engineer_name, len(own), repos, cells))
    return Grid(
        span=days,
        days=columns,
        rows=sorted(rows, key=lambda r: (-r.commits, r.name, r.engineer_id)),
        earlier=since - timedelta(days=1) if since > first else None,
        later=min(last_day + timedelta(days=days), anchor) if last_day < anchor else None,
        estimated=frozenset(item.repo_id for item in commits if item.estimated),
    )
