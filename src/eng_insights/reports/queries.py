"""Activity queries. They only read, and need the engineers / engineer_emails tables."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from statistics import median

from eng_insights.reports.impact import impact
from eng_insights.reports.types import (
    ActivityFilter,
    CommitImpact,
    LeaderRow,
    Metric,
    Period,
    RecentCommit,
    RepoOverview,
    SeriesPoint,
)

# Inner joins drop commits whose email is not mapped to an engineer.
_FROM = """
FROM commits c
JOIN repos r ON r.id = c.repo_id
JOIN engineer_emails ee ON ee.email = lower(c.author_email)
JOIN engineers e ON e.id = ee.engineer_id
"""
_COUNTED_FILES = "JOIN commit_files f ON f.commit_id = c.id AND f.is_generated = 0"


def _where(flt: ActivityFilter) -> tuple[str, list[object]]:
    clauses = ["c.is_merge = 0"]
    params: list[object] = []
    if not flt.include_bots:
        clauses.append("e.is_bot = 0")
    for column, ids in (("c.repo_id", flt.repo_ids), ("e.id", flt.engineer_ids)):
        if ids is not None:
            clauses.append(f"{column} IN ({', '.join('?' * len(ids))})")
            params.extend(ids)
    # Stored timestamps are UTC ISO-8601 with +00:00, so string order is time order.
    for operator, day in ((">=", flt.since), ("<", flt.until)):
        if day is not None:
            clauses.append(f"c.authored_at {operator} ?")
            params.append(f"{day.isoformat()}T00:00:00+00:00")
    return "WHERE " + " AND ".join(clauses), params


def counted_commits(conn: sqlite3.Connection, flt: ActivityFilter) -> list[sqlite3.Row]:
    """One row per counted commit, oldest first, with line and file totals."""
    where, params = _where(flt)
    return conn.execute(
        f"""
        SELECT c.id AS commit_id, c.repo_id, r.name AS repo_name, c.sha,
               e.id AS engineer_id, e.display_name AS engineer_name, c.authored_at, c.message,
               COALESCE(SUM(f.added), 0) AS lines_added,
               COALESCE(SUM(f.deleted), 0) AS lines_deleted,
               COUNT(DISTINCT f.path) AS files_touched
        {_FROM} LEFT {_COUNTED_FILES}
        {where}
        GROUP BY c.id
        ORDER BY c.authored_at, c.id
        """,
        params,
    ).fetchall()


def _distinct_files(conn: sqlite3.Connection, flt: ActivityFilter) -> dict[int, int]:
    where, params = _where(flt)
    rows = conn.execute(
        f"""
        SELECT engineer_id, COUNT(*) FROM (
            SELECT DISTINCT e.id AS engineer_id, c.repo_id, f.path {_FROM} {_COUNTED_FILES} {where}
        ) GROUP BY engineer_id
        """,
        params,
    )
    return {engineer_id: count for engineer_id, count in rows}


def _by_engineer(commits: list[sqlite3.Row]) -> dict[int, list[sqlite3.Row]]:
    grouped: dict[int, list[sqlite3.Row]] = defaultdict(list)
    for commit in commits:
        grouped[commit["engineer_id"]].append(commit)
    return grouped


_METRICS: dict[str, Callable[[LeaderRow], int]] = {
    "commits": lambda row: row.commits,
    "lines": lambda row: row.lines_added + row.lines_deleted,
    "active_days": lambda row: row.active_days,
}


def leaderboard(
    conn: sqlite3.Connection, flt: ActivityFilter, metric: Metric = "commits"
) -> list[LeaderRow]:
    """One row per engineer. `metric` only chooses the order; every component is returned."""
    value = _METRICS[metric]
    files = _distinct_files(conn, flt)
    rows = []
    for engineer_id, commits in _by_engineer(counted_commits(conn, flt)).items():
        sizes = sorted(c["lines_added"] + c["lines_deleted"] for c in commits)
        rows.append(
            LeaderRow(
                engineer_id=engineer_id,
                name=commits[0]["engineer_name"],
                commits=len(commits),
                lines_added=sum(c["lines_added"] for c in commits),
                lines_deleted=sum(c["lines_deleted"] for c in commits),
                files_touched=files.get(engineer_id, 0),
                active_days=len({c["authored_at"][:10] for c in commits}),
                median_size=median(sizes),
                p90_size=sizes[math.ceil(0.9 * len(sizes)) - 1],
                first_commit=commits[0]["authored_at"],
                last_commit=commits[-1]["authored_at"],
            )
        )
    return sorted(rows, key=lambda row: (-value(row), row.name, row.engineer_id))


def _period_start(day: date, period: Period) -> date:
    if period == "month":
        return day.replace(day=1)
    return day - timedelta(days=day.weekday()) if period == "week" else day


def _periods(first: date, last: date, period: Period) -> list[date]:
    """The start of every period from the one holding `first` to the one holding `last`."""
    # From any period's start, this many days later is always inside the next period.
    step = timedelta(days={"day": 1, "week": 7, "month": 31}[period])
    start, end = _period_start(first, period), _period_start(last, period)
    starts = []
    while start <= end:
        starts.append(start)
        start = _period_start(start + step, period)
    return starts


def commit_series(
    conn: sqlite3.Connection, flt: ActivityFilter, period: Period = "week"
) -> list[SeriesPoint]:
    """Zero-filled points, grouped by engineer (most commits first), then by period."""
    commits = counted_commits(conn, flt)
    if not commits:
        return []
    first = flt.since or date.fromisoformat(commits[0]["authored_at"][:10])
    last = (
        flt.until - timedelta(days=1)
        if flt.until
        else date.fromisoformat(commits[-1]["authored_at"][:10])
    )
    periods = _periods(first, last, period)

    points = []
    groups = _by_engineer(commits).items()
    for engineer_id, own in sorted(
        groups, key=lambda g: (-len(g[1]), g[1][0]["engineer_name"], g[0])
    ):
        totals = {p: [0, 0, 0] for p in periods}
        for commit in own:
            day = date.fromisoformat(commit["authored_at"][:10])
            total = totals[_period_start(day, period)]
            total[0] += 1
            total[1] += commit["lines_added"]
            total[2] += commit["lines_deleted"]
        name = own[0]["engineer_name"]
        points.extend(SeriesPoint(engineer_id, name, p, *totals[p]) for p in periods)
    return points


def recent_commits(
    conn: sqlite3.Connection, flt: ActivityFilter, days: int = 14, now: datetime | None = None
) -> list[RecentCommit]:
    """Newest first, from the last `days` UTC calendar days including today.

    Applied on top of any `since` / `until` in the filter. A naive `now` is taken as UTC.
    """
    now = now or datetime.now(UTC)
    today = (now if now.tzinfo is None else now.astimezone(UTC)).date()
    since, until = today - timedelta(days=days - 1), today + timedelta(days=1)
    window = replace(
        flt,
        since=max(since, flt.since) if flt.since else since,
        until=min(until, flt.until) if flt.until else until,
    )
    return [_summary(c) for c in reversed(counted_commits(conn, window))]


def _summary(commit: sqlite3.Row) -> RecentCommit:
    return RecentCommit(
        sha=commit["sha"],
        repo_name=commit["repo_name"],
        engineer_id=commit["engineer_id"],
        engineer_name=commit["engineer_name"],
        authored_at=commit["authored_at"],
        subject=commit["message"].strip().split("\n", 1)[0].rstrip(),
        lines_added=commit["lines_added"],
        lines_deleted=commit["lines_deleted"],
        files_touched=commit["files_touched"],
    )


def commit_impacts(conn: sqlite3.Connection, flt: ActivityFilter) -> list[CommitImpact]:
    """Every counted commit with its impact, oldest first.

    A commit found in several repositories, such as a fork and its source, is returned once.
    """
    engineer_of = dict(conn.execute("SELECT email, engineer_id FROM engineer_emails").fetchall())
    where, params = _where(flt)
    files: dict[int, list[list[int]]] = defaultdict(list)
    estimated = set()
    reworked: dict[int, int | None] = defaultdict(int)
    for commit_id, engineer_id, added, deleted, edits, recent in conn.execute(
        f"SELECT c.id, e.id, f.added, f.deleted, f.edits, f.recent {_FROM} {_COUNTED_FILES} {where}", params
    ):
        if edits is None:
            estimated.add(commit_id)
        if recent is None or reworked[commit_id] is None:
            reworked[commit_id] = None
        else:
            reworked[commit_id] += sum(
                lines
                for email, lines in json.loads(recent).items()
                if engineer_of.get(email) == engineer_id
            )
        files[commit_id].append(
            [max(added or 0, deleted or 0)] if edits is None else json.loads(edits)
        )
    unique: dict[str, sqlite3.Row] = {}
    for commit in counted_commits(conn, flt):
        unique.setdefault(commit["sha"], commit)
    return [
        CommitImpact(
            commit=_summary(c),
            repo_id=c["repo_id"],
            impact=impact(files[c["commit_id"]]),
            edits=sum(1 for edits in files[c["commit_id"]] for lines in edits if lines),
            lines=sum(map(sum, files[c["commit_id"]])),
            estimated=c["commit_id"] in estimated,
            reworked=reworked[c["commit_id"]],
        )
        for c in unique.values()
    ]


def repo_overview(conn: sqlite3.Connection, flt: ActivityFilter) -> RepoOverview:
    """Totals for the filter, including how many commits were left out as bots."""
    where, params = _where(flt)
    commits, contributors, first, last = conn.execute(
        f"SELECT COUNT(*), COUNT(DISTINCT e.id), MIN(c.authored_at), MAX(c.authored_at) "
        f"{_FROM} {where}",
        params,
    ).fetchone()
    excluded = 0
    if not flt.include_bots:
        where, params = _where(replace(flt, include_bots=True))
        excluded = conn.execute(
            f"SELECT COUNT(*) {_FROM} {where} AND e.is_bot = 1", params
        ).fetchone()[0]
    return RepoOverview(commits, contributors, first, last, excluded)
