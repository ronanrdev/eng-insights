"""The `report` command: plain-text tables over the activity queries."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Sequence
from datetime import date

from eng_insights import db
from eng_insights.reports import queries
from eng_insights.reports.types import ActivityFilter


def _positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def add_report_parser(subparsers: argparse._SubParsersAction) -> None:
    report = subparsers.add_parser("report", help="print activity tables")
    kinds = report.add_subparsers(dest="report", required=True)
    for kind in ("leaderboard", "weekly", "recent"):
        parser = kinds.add_parser(kind)
        parser.add_argument("--repo", action="append", metavar="URL", help="repeatable")
        parser.add_argument("--since", type=date.fromisoformat, help="UTC date, inclusive")
        parser.add_argument("--until", type=date.fromisoformat, help="UTC date, exclusive")
        parser.add_argument("--include-bots", action="store_true")
        if kind == "leaderboard":
            parser.add_argument(
                "--metric", choices=("commits", "lines", "active_days"), default="commits"
            )
        if kind == "recent":
            parser.add_argument("--days", type=_positive_int, default=14)


def _print_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    """Numbers align right, everything else left."""
    if not rows:
        print("no matching commits")
        return
    widths = [max(len(str(cell)) for cell in column) for column in zip(headers, *rows, strict=True)]
    numeric = [isinstance(cell, int | float) for cell in rows[0]]
    for row in (headers, *rows):
        cells = [
            str(cell).rjust(width) if right else str(cell).ljust(width)
            for cell, width, right in zip(row, widths, numeric, strict=True)
        ]
        print("  ".join(cells).rstrip())


def run_report(args: argparse.Namespace, conn: sqlite3.Connection) -> int:
    repo_ids = None
    if args.repo:
        found = [(url, db.find_repo_by_url(conn, url)) for url in args.repo]
        missing = [url for url, row in found if row is None]
        if missing:
            print(f"error: repository not registered: {', '.join(missing)}", file=sys.stderr)
            return 1
        repo_ids = tuple(row["id"] for _, row in found)
    flt = ActivityFilter(repo_ids, args.since, args.until, include_bots=args.include_bots)

    if args.report == "leaderboard":
        _print_table(
            ("engineer", "commits", "added", "deleted", "files", "active days", "median", "p90",
             "first", "last"),
            [(r.name, r.commits, r.lines_added, r.lines_deleted, r.files_touched, r.active_days,
              r.median_size, r.p90_size, r.first_commit[:10], r.last_commit[:10])
             for r in queries.leaderboard(conn, flt, args.metric)],
        )  # fmt: skip
    elif args.report == "weekly":
        points = [p for p in queries.commit_series(conn, flt) if p.commits]
        points.sort(key=lambda p: p.period_start)
        _print_table(
            ("week of", "engineer", "commits", "added", "deleted"),
            [(p.period_start, p.name, p.commits, p.lines_added, p.lines_deleted) for p in points],
        )
    else:
        _print_table(
            ("when (UTC)", "repository", "sha", "engineer", "added", "deleted", "files", "subject"),
            [(c.authored_at[:16].replace("T", " "), c.repo_name, c.sha[:7], c.engineer_name,
              c.lines_added, c.lines_deleted, c.files_touched, c.subject)
             for c in queries.recent_commits(conn, flt, args.days)],
        )  # fmt: skip
    return 0
