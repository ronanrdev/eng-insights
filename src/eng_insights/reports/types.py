"""Inputs and results of the activity queries."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal

Metric = Literal["commits", "lines", "active_days"]
Period = Literal["day", "week", "month"]


@dataclass(frozen=True)
class ActivityFilter:
    """`None` means no restriction; an empty tuple of ids matches nothing.

    `since` is inclusive and `until` exclusive, both UTC dates.
    """

    repo_ids: tuple[int, ...] | None = None
    since: date | None = None
    until: date | None = None
    engineer_ids: tuple[int, ...] | None = None
    include_bots: bool = False


@dataclass(frozen=True)
class LeaderRow:
    engineer_id: int
    name: str
    commits: int
    lines_added: int
    lines_deleted: int
    files_touched: int  # distinct (repository, path) pairs
    active_days: int
    median_size: float
    p90_size: int
    first_commit: str
    last_commit: str


@dataclass(frozen=True)
class SeriesPoint:
    engineer_id: int
    name: str
    period_start: date
    commits: int
    lines_added: int
    lines_deleted: int


@dataclass(frozen=True)
class RecentCommit:
    sha: str
    repo_name: str
    engineer_id: int
    engineer_name: str
    authored_at: str
    subject: str
    lines_added: int
    lines_deleted: int
    files_touched: int


@dataclass(frozen=True)
class CommitImpact:
    """How big and how scattered one commit is, with every number that went into it."""

    commit: RecentCommit
    repo_id: int
    impact: float
    edits: int  # separate places changed
    lines: int  # a replaced line counts once
    estimated: bool  # edits were never measured, so each file counts as one
    reworked: int | None  # lines replaced that the same person had just written; None: not measured


@dataclass(frozen=True)
class RepoOverview:
    commits: int
    contributors: int
    first_commit: str | None
    last_commit: str | None
    bot_commits_excluded: int
