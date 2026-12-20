"""Payloads shared by the JSON endpoints and the pages, so both always agree."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta

from eng_insights import db
from eng_insights.reports import queries
from eng_insights.reports.types import (
    ActivityFilter,
    LeaderRow,
    Period,
    RecentCommit,
    SeriesPoint,
)
from eng_insights.web.ranges import normalise_range_key, resolve_range

PALETTE_SIZE = 8
# Weekly bars for longer ranges than this would be too thin to read.
MAX_WEEKLY_DAYS = 730
SORTS = ("commits", "lines", "active_days")
_MAX_ID = 2**63 - 1


class NotFound(Exception):
    """The requested repository or contributor does not exist."""


@dataclass(frozen=True)
class View:
    """One repository seen through the filters in the URL."""

    repo: sqlite3.Row
    range: str
    bots: bool
    sort: str
    flt: ActivityFilter
    anchor: date | None  # UTC date of the latest counted commit

    @property
    def period(self) -> Period:
        since, until = self.flt.since, self.flt.until
        long = since and until and (until - since).days > MAX_WEEKLY_DAYS
        return "month" if long else "week"

    @property
    def bounds(self) -> dict[str, str | None]:
        since, until = self.flt.since, self.flt.until
        return {
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
        }


def resolve_view(
    conn: sqlite3.Connection,
    repo_id: int,
    range_key: str | None = None,
    bots: str | None = None,
    sort: str | None = None,
) -> View:
    """Unknown filter values fall back to their defaults. Raises NotFound for an unknown id."""
    repo = db.get_repo(conn, repo_id) if repo_id <= _MAX_ID else None
    if repo is None:
        raise NotFound("repository not found")
    flt = ActivityFilter(repo_ids=(repo_id,), include_bots=bots == "1")
    total = queries.repo_overview(conn, flt)
    anchor = date.fromisoformat(total.last_commit[:10]) if total.last_commit else None
    since, until = resolve_range(range_key, anchor)
    if anchor and since is None:  # "all": spell out the real dates
        since = date.fromisoformat(total.first_commit[:10])
        until = anchor + timedelta(days=1)
    return View(
        repo=repo,
        range=normalise_range_key(range_key),
        bots=flt.include_bots,
        sort=sort if sort in SORTS else "commits",
        flt=replace(flt, since=since, until=until),
        anchor=anchor,
    )


def overview(conn: sqlite3.Connection, view: View, sync_state: str) -> dict:
    repo = {key: view.repo[key] for key in ("id", "name", "url", "last_synced_at")}
    totals = asdict(queries.repo_overview(conn, view.flt))
    return {"repo": {**repo, "sync_state": sync_state}, **totals, **view.bounds}


def color_slots(conn: sqlite3.Connection, view: View) -> dict[int, int]:
    """Palette slot (1-8) for each contributor named in this view's chart.

    The repository's all-time top eight own their slots whatever the filters. Anyone else in the
    chart takes the lowest slot free in it, so no two people in one chart share a colour.
    """
    everyone = ActivityFilter(repo_ids=view.flt.repo_ids, include_bots=True)
    all_time = sorted(
        queries.leaderboard(conn, everyone), key=lambda r: (-r.commits, r.engineer_id)
    )
    rank = {row.engineer_id: n for n, row in enumerate(all_time)}
    charted = [r.engineer_id for r in queries.leaderboard(conn, view.flt)[:PALETTE_SIZE]]
    charted.sort(key=rank.__getitem__)
    slots = {e: rank[e] + 1 for e in charted if rank[e] < PALETTE_SIZE}
    free = [n for n in range(1, PALETTE_SIZE + 1) if n not in slots.values()]
    for engineer_id in charted:
        if engineer_id not in slots:
            slots[engineer_id] = free.pop(0)
    return slots


def _totals(groups: list[list[SeriesPoint]]) -> dict[str, list[int]]:
    """Sum aligned point lists period by period."""
    columns = list(zip(*groups, strict=True))
    return {
        "commits": [sum(p.commits for p in column) for column in columns],
        "lines": [sum(p.lines_added + p.lines_deleted for p in column) for column in columns],
    }


def _grouped(points: list[SeriesPoint]) -> list[list[SeriesPoint]]:
    groups: dict[int, list[SeriesPoint]] = {}
    for point in points:
        groups.setdefault(point.engineer_id, []).append(point)
    return list(groups.values())


def _series_payload(
    view: View, named: list[list[SeriesPoint]], rest: list[list[SeriesPoint]], slots: dict[int, int]
) -> dict:
    return {
        "period": view.period,
        **view.bounds,
        "periods": [p.period_start.isoformat() for p in named[0]] if named else [],
        "series": [
            {
                "engineer_id": points[0].engineer_id,
                "name": points[0].name,
                "color_slot": slots.get(points[0].engineer_id),
                **_totals([points]),
            }
            for points in named
        ],
        "other": _totals(rest) if rest else None,
    }


def series(conn: sqlite3.Connection, view: View, top: int = PALETTE_SIZE) -> dict:
    groups = _grouped(queries.commit_series(conn, view.flt, view.period))
    return _series_payload(view, groups[:top], groups[top:], color_slots(conn, view))


def contributor_view(conn: sqlite3.Connection, view: View, engineer_id: int) -> tuple[View, str]:
    """Narrow a view to one person; return it with their name.

    Bots are always included here: opening a bot's own page should show its commits.
    """
    if engineer_id > _MAX_ID:
        raise NotFound("contributor not found")
    own = ActivityFilter(view.flt.repo_ids, engineer_ids=(engineer_id,), include_bots=True)
    rows = queries.leaderboard(conn, own)
    if not rows:
        raise NotFound("contributor not found")
    flt = replace(view.flt, engineer_ids=(engineer_id,), include_bots=True)
    return replace(view, flt=flt), rows[0].name


def contributor_series(conn: sqlite3.Connection, view: View, engineer_id: int) -> dict:
    """One series, coloured as on the dashboard (no slot if the dashboard folds it into Other)."""
    own, name = contributor_view(conn, view, engineer_id)
    points = queries.commit_series(conn, own.flt, view.period)
    if not points:
        # Nothing in range: borrow the repository's periods so the chart shows zeros.
        groups = _grouped(queries.commit_series(conn, view.flt, view.period))
        points = [replace(p, engineer_id=engineer_id, name=name, commits=0, lines_added=0,
                          lines_deleted=0) for p in (groups[0] if groups else [])]  # fmt: skip
    return _series_payload(view, [points] if points else [], [], color_slots(conn, view))


def leaderboard(conn: sqlite3.Connection, view: View) -> list[LeaderRow]:
    return queries.leaderboard(conn, view.flt, view.sort)


def recent(conn: sqlite3.Connection, view: View, days: int | None = 14) -> list[RecentCommit]:
    """Newest first, counted back from the latest commit. `days=None` means the whole range."""
    if view.anchor is None:
        return []
    if days is None:
        days = (view.anchor - view.flt.since).days + 1
    now = datetime.combine(view.anchor, datetime.min.time())
    return queries.recent_commits(conn, view.flt, days, now)


def index_rows(conn: sqlite3.Connection) -> list[dict]:
    return [
        {
            "repo": repo,
            "totals": queries.repo_overview(conn, ActivityFilter(repo_ids=(repo["id"],))),
        }
        for repo in db.list_repos(conn)
    ]
