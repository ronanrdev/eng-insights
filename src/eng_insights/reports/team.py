"""Compare the members of a team on a few measures."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from statistics import median
from typing import Literal

from eng_insights.reports.queries import commit_impacts
from eng_insights.reports.types import ActivityFilter, CommitImpact

# One huge commit, often an automatic reformat, should not decide a person's total.
MAX_COMMIT_IMPACT = 100
# With less code than this, a handful of lines decides the percentage.
MIN_REWORK_LINES = 100


@dataclass(frozen=True)
class MemberStats:
    """`None` means there is too little to work the value out from."""

    engineer_id: int
    name: str
    commits: int
    active_days: int
    impact: float | None
    typical_impact: float | None
    rework: float | None  # percent of changed lines


@dataclass(frozen=True)
class Metric:
    key: str  # a field of MemberStats
    label: str
    short: str
    better: Literal["high", "low"]
    unit: str = ""
    skewed: bool = False  # a few people are often far ahead, so a logarithmic axis helps


METRICS = {
    metric.key: metric
    for metric in (
        Metric("impact", "Impact (total)", "impact", "high", skewed=True),
        Metric("rework", "Rework", "rework", "low", "%"),
        Metric("typical_impact", "Impact per commit (median)", "impact per commit", "high"),
        Metric("commits", "Commits", "commit count", "high", skewed=True),
        Metric("active_days", "Active days", "active days", "high"),
    )
}


def _stats(engineer_id: int, name: str, commits: Sequence[CommitImpact]) -> MemberStats:
    impacts = [min(c.impact, MAX_COMMIT_IMPACT) for c in commits]
    measured = [c for c in commits if c.reworked is not None]
    lines = sum(c.lines for c in measured)
    return MemberStats(
        engineer_id=engineer_id,
        name=name,
        commits=len(commits),
        active_days=len({c.commit.authored_at[:10] for c in commits}),
        impact=sum(impacts) if commits else None,
        typical_impact=median(impacts) if commits else None,
        rework=min(100.0, 100 * sum(c.reworked for c in measured) / lines)
        if lines >= MIN_REWORK_LINES
        else None,
    )


def member_stats(
    conn: sqlite3.Connection, members: Sequence[sqlite3.Row], since: date, until: date
) -> tuple[list[MemberStats], bool]:
    """One entry per member, in the order given, and whether some rework was never measured."""
    flt = ActivityFilter(engineer_ids=tuple(m["id"] for m in members), include_bots=True)
    commits: dict[int, list[CommitImpact]] = defaultdict(list)
    for item in commit_impacts(conn, replace(flt, since=since, until=until)):
        commits[item.commit.engineer_id].append(item)
    unmeasured = any(item.reworked is None for own in commits.values() for item in own)
    return [_stats(m["id"], m["display_name"], commits[m["id"]]) for m in members], unmeasured
