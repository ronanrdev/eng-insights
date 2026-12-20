from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from reports_helpers import change, seed

from eng_insights.reports.queries import (
    commit_series,
    counted_commits,
    leaderboard,
    recent_commits,
    repo_overview,
)
from eng_insights.reports.types import ActivityFilter

ALL = ActivityFilter()


def at(day, time="09:00:00"):
    return f"{day}T{time}+00:00"


def names(rows):
    return [r.name for r in rows]


# Shared counting rules


def test_merges_are_ignored(db_conn):
    seed(db_conn, [{"by": "A"}] * 3 + [{"by": "A", "merge": True}], {"A": False})
    assert leaderboard(db_conn, ALL)[0].commits == 3


def test_bots_are_excluded_by_default(db_conn):
    seed(db_conn, [{"by": "Bot"}] * 5 + [{"by": "A"}] * 2, {"A": False, "Bot": True})
    assert names(leaderboard(db_conn, ALL)) == ["A"]
    assert names(leaderboard(db_conn, ActivityFilter(include_bots=True))) == ["Bot", "A"]


def test_generated_and_binary_files_do_not_count(db_conn):
    files = [
        change("src/a.py", 10, 2),
        change("package-lock.json", 5000, 100, generated=True),
        change("logo.png", None, None, generated=True),
    ]
    seed(db_conn, [{"by": "A", "files": files}], {"A": False})
    [row] = leaderboard(db_conn, ALL)
    assert (row.lines_added, row.lines_deleted, row.files_touched) == (10, 2, 1)
    assert row.median_size == row.p90_size == 12
    assert counted_commits(db_conn, ALL)[0]["files_touched"] == 1


def test_lockfile_only_commit_counts_with_size_zero(db_conn):
    files = [change("package-lock.json", 5000, 100, generated=True)]
    seed(db_conn, [{"by": "A", "files": files}], {"A": False})
    [row] = leaderboard(db_conn, ALL)
    assert (row.commits, row.p90_size, row.files_touched) == (1, 0, 0)


def test_date_bounds(db_conn):
    first, second = at("2026-01-01", "23:59:59"), at("2026-01-02", "00:00:00")
    seed(db_conn, [{"by": "A", "at": first}, {"by": "A", "at": second}], {"A": False})

    def times(**kw):
        return [c["authored_at"] for c in counted_commits(db_conn, ActivityFilter(**kw))]

    assert times(since=date(2026, 1, 2)) == [second]
    assert times(until=date(2026, 1, 2)) == [first]


def test_unmapped_emails_are_skipped_and_mapped_ones_ignore_case(db_conn):
    seed(
        db_conn,
        [{"by": "A", "email": "A@EXAMPLE.com"}, {"by": "A", "email": "new@example.com"}],
        {"A": False},
    )
    assert repo_overview(db_conn, ALL).commits == 1


def test_repository_and_engineer_filters(db_conn):
    ids = seed(
        db_conn,
        [{"by": "A"}, {"by": "B"}, {"by": "B", "repo": "acme/two"}],
        {"A": False, "B": False},
    )
    assert len(counted_commits(db_conn, ActivityFilter(repo_ids=(1,)))) == 2
    assert len(counted_commits(db_conn, ActivityFilter(engineer_ids=(ids["B"],)))) == 2
    assert counted_commits(db_conn, ActivityFilter(repo_ids=())) == []


# Leaderboard


def test_ties_are_broken_by_name(db_conn):
    seed(
        db_conn,
        [{"by": "C"}] * 5 + [{"by": "B"}] * 9 + [{"by": "A"}] * 5,
        {"C": False, "B": False, "A": False},
    )
    assert names(leaderboard(db_conn, ALL)) == ["B", "A", "C"]


def test_metric_changes_the_order(db_conn):
    small = {"by": "A", "files": [change(added=6, deleted=4)]}
    big = {"by": "B", "files": [change(added=150, deleted=50)]}
    seed(db_conn, [small] * 3 + [big], {"A": False, "B": False})
    assert names(leaderboard(db_conn, ALL, "commits")) == ["A", "B"]
    assert names(leaderboard(db_conn, ALL, "lines")) == ["B", "A"]


def test_distribution(db_conn):
    sizes = [100, 2, 4, 1, 3]
    seed(db_conn, [{"by": "A", "files": [change(added=s)]} for s in sizes], {"A": False})
    [row] = leaderboard(db_conn, ALL)
    assert (row.median_size, row.p90_size) == (3, 100)


def test_p90_is_nearest_rank(db_conn):
    commits = [{"by": "A", "files": [change(added=s)]} for s in range(1, 11)]
    seed(db_conn, commits, {"A": False})
    [row] = leaderboard(db_conn, ALL)
    assert (row.median_size, row.p90_size) == (5.5, 9)


def test_active_days_and_first_and_last(db_conn):
    days = ["2026-01-05", "2026-01-05", "2026-01-05", "2026-01-09"]
    seed(db_conn, [{"by": "A", "at": at(d)} for d in days], {"A": False})
    [row] = leaderboard(db_conn, ALL, "active_days")
    assert row.active_days == 2
    assert (row.first_commit, row.last_commit) == (at("2026-01-05"), at("2026-01-09"))


def test_files_are_distinct_per_repository(db_conn):
    commits = [{"by": "A"}, {"by": "A"}, {"by": "A", "repo": "acme/two"}]
    seed(db_conn, commits, {"A": False})
    assert leaderboard(db_conn, ALL)[0].files_touched == 2


def test_nothing_matches(db_conn):
    seed(db_conn, [], {"A": False})
    assert leaderboard(db_conn, ALL) == []
    assert commit_series(db_conn, ALL) == []
    assert recent_commits(db_conn, ALL) == []
    overview = repo_overview(db_conn, ALL)
    assert (overview.commits, overview.first_commit) == (0, None)


# Time series


def test_gaps_are_zero_filled(db_conn):
    days = ["2026-01-05", "2026-01-19"]
    seed(db_conn, [{"by": "A", "at": at(d)} for d in days], {"A": False})
    points = commit_series(db_conn, ALL)
    assert [(p.period_start, p.commits, p.lines_added) for p in points] == [
        (date(2026, 1, 5), 1, 1),
        (date(2026, 1, 12), 0, 0),
        (date(2026, 1, 19), 1, 1),
    ]


def test_weeks_start_on_monday(db_conn):
    days = ["2026-01-04", "2026-01-05"]
    seed(db_conn, [{"by": "A", "at": at(d)} for d in days], {"A": False})
    assert [p.period_start for p in commit_series(db_conn, ALL)] == [
        date(2025, 12, 29),
        date(2026, 1, 5),
    ]


def test_every_engineer_has_the_same_periods(db_conn):
    commits = [{"by": "A", "at": at("2026-01-06")}] + [{"by": "B", "at": at("2026-01-20")}] * 2
    seed(db_conn, commits, {"A": False, "B": False})
    flt = ActivityFilter(since=date(2026, 1, 5), until=date(2026, 2, 2))
    points = commit_series(db_conn, flt)
    by_name = {n: [p.period_start for p in points if p.name == n] for n in "AB"}
    assert len(by_name["A"]) == 4
    assert by_name["A"] == by_name["B"]
    assert points[0].name == "B"


def test_daily_series_stops_before_until(db_conn):
    seed(db_conn, [{"by": "A", "at": at("2026-01-06")}], {"A": False})
    flt = ActivityFilter(since=date(2026, 1, 5), until=date(2026, 1, 8))
    assert [p.commits for p in commit_series(db_conn, flt, "day")] == [0, 1, 0]


# Recent feed and overview


@pytest.mark.parametrize(
    "now",
    [
        datetime(2026, 1, 15),
        datetime(2026, 1, 15, 23, 59, tzinfo=UTC),
        datetime(2026, 1, 16, 8, tzinfo=timezone(timedelta(hours=11))),
    ],
)
def test_recent_window_and_order(db_conn, now):
    days = ["2026-01-01", "2026-01-02", "2026-01-14"]
    seed(db_conn, [{"by": "A", "at": at(d)} for d in days], {"A": False})
    rows = recent_commits(db_conn, ALL, now=now)
    assert [r.authored_at[:10] for r in rows] == ["2026-01-14", "2026-01-02"]


def test_recent_subject_and_filter_bounds(db_conn):
    commits = [
        {"by": "A", "at": at("2026-01-10"), "message": "Fix bug\n\nLonger explanation"},
        {"by": "A", "at": at("2026-01-12")},
    ]
    seed(db_conn, commits, {"A": False})
    flt = ActivityFilter(until=date(2026, 1, 12))
    [row] = recent_commits(db_conn, flt, now=datetime(2026, 1, 15))
    assert (row.subject, row.engineer_name, row.repo_name) == ("Fix bug", "A", "acme/one")


def test_overview_totals(db_conn):
    people = [{"by": n} for n in "AABBBCCCCC"]
    bots = [{"by": "Bot"}] * 4 + [{"by": "Bot", "merge": True}]
    seed(db_conn, people + bots, {"A": False, "B": False, "C": False, "Bot": True})
    overview = repo_overview(db_conn, ALL)
    assert (overview.commits, overview.contributors, overview.bot_commits_excluded) == (10, 3, 4)
    with_bots = repo_overview(db_conn, ActivityFilter(include_bots=True))
    assert (with_bots.commits, with_bots.bot_commits_excluded) == (14, 0)


def test_monthly_series(db_conn):
    days = ["2025-12-31", "2026-01-31", "2026-03-01"]
    seed(db_conn, [{"by": "A", "at": at(d)} for d in days], {"A": False})
    assert [(p.period_start.isoformat(), p.commits) for p in commit_series(db_conn, ALL, "month")] == [
        ("2025-12-01", 1),
        ("2026-01-01", 1),
        ("2026-02-01", 0),
        ("2026-03-01", 1),
    ]
