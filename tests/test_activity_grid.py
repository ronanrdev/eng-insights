import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from reports_helpers import change, seed

from eng_insights import db
from eng_insights.reports.impact import impact
from eng_insights.reports.queries import commit_impacts
from eng_insights.reports.types import ActivityFilter
from eng_insights.web.activity import build_grid, commit_url, diameter
from eng_insights.web.app import create_app


def edited(path, *edits, **kwargs):
    return replace(change(path, sum(edits), **kwargs), edits=edits)


def circles(html):
    return re.findall(r'data-subject="(.*?)" data-detail="(.*?)"', html)


@pytest.fixture
def page(tmp_path):
    def get(commits, query="", people=None, path="/repos/1/activity"):
        db_path = tmp_path / "ei.db"
        conn = db.connect(db_path)
        db.init_schema(conn)
        seed(conn, commits, people or {"Ann": False, "Bob": False})
        conn.close()
        response = TestClient(create_app(db_path, tmp_path)).get(f"{path}{query}")
        assert response.status_code == 200
        return response.text

    return get


def at(day, hour=9):
    return f"2026-03-{day:02}T{hour:02}:00:00+00:00"


def test_scattered_edits_beat_one_long_block():
    assert impact([[100]]) == pytest.approx(6.66, abs=0.01)
    assert impact([[5, 5, 5], [5, 5, 5], [5, 5]]) == pytest.approx(24.68, abs=0.01)


def test_unchanged_files_do_not_count():
    assert impact([]) == impact([[], []]) == impact([[0]]) == 0
    assert impact([[1], [], []]) == 1


def test_commit_impacts_reports_its_inputs_and_skips_generated_files(db_conn):
    files = [edited("a.py", 3, 1), edited("b.py", 1), edited("uv.lock", 500, generated=True)]
    seed(db_conn, [{"by": "Ann", "files": files}], {"Ann": False})
    (item,) = commit_impacts(db_conn, ActivityFilter())
    assert (item.impact, item.commit.files_touched, item.edits, item.lines) == (6, 2, 3, 5)
    assert item.estimated is False


def test_unmeasured_commits_are_estimated_from_lines(db_conn):
    seed(db_conn, [{"by": "Ann", "files": [change("a.py", 3, 7)]}], {"Ann": False})
    (item,) = commit_impacts(db_conn, ActivityFilter())
    assert (item.impact, item.edits, item.lines, item.estimated) == (3, 1, 7, True)


def test_circle_area_follows_impact_within_limits():
    assert (diameter(0), diameter(25), diameter(100), diameter(5000)) == (6, 18, 36, 36)


def test_commit_links_only_for_github():
    assert commit_url("https://github.com/a/b.git", "c1") == "https://github.com/a/b/commit/c1"
    assert commit_url("git@example.com:a/b.git", "c1") is None


def test_a_cell_holds_every_commit_of_the_day(page):
    html = page([
        {"by": "Ann", "at": at(9), "message": "one", "files": [edited("a.py", 3, 1)]},
        {"by": "Ann", "at": at(9, 10), "message": "two"},
        {"by": "Ann", "at": at(9, 11), "message": "three"},
        {"by": "Bob", "at": at(10), "message": "four"},
    ])  # fmt: skip
    cells = [circles(cell) for cell in re.findall(r"<td.*?</td>", html, re.DOTALL)]
    assert len(cells) == 2 * 14
    assert [[subject for subject, _ in cell] for cell in cells if cell] == [
        ["one", "two", "three"], ["four"]]  # fmt: skip
    assert circles(html)[0][1] == "Impact 3.0: 1 file, 2 separate edits, 4 lines"


def test_windows_page_through_time(page):
    commits = [{"by": "Ann", "at": at(1), "message": "old"}, {"by": "Bob", "at": at(31), "message": "new"}]
    latest = page(commits)
    assert [subject for subject, _ in circles(latest)] == ["new"]
    assert "end=2026-03-17" in latest and "Later" not in latest


def test_earlier_window(page):
    commits = [{"by": "Ann", "at": at(1), "message": "old"}, {"by": "Bob", "at": at(31), "message": "new"}]
    html = page(commits, "?end=2026-03-05")
    assert [subject for subject, _ in circles(html)] == ["old"]
    assert "Earlier" not in html and "end=2026-03-19" in html


@pytest.mark.parametrize("query", ["?days=banana&end=banana", "?days=0", "?end=9999-12-31"])
def test_unusable_filters_fall_back(page, query):
    html = page([{"by": "Ann", "at": at(31), "message": "new"}], query)
    assert "18 Mar 2026 to 31 Mar 2026" in html
    assert len(circles(html)) == 1


def test_first_possible_date_is_safe(page):
    assert len(circles(page([{"by": "Ann", "at": at(31)}], "?end=0001-01-01&days=90"))) == 1


def test_bots_are_hidden_unless_included(page):
    people = {"Ann": False, "ci[bot]": True}
    html = page([{"by": "Ann", "at": at(9)}, {"by": "ci[bot]", "at": at(9)}], "?bots=1", people)
    assert len(circles(html)) == 2


def test_moves_are_shown_but_marked_empty(page):
    html = page([{"by": "Ann", "at": at(9), "files": [replace(change("a.py", 0, 0), edits=())]}])
    assert "commit empty" in html and "No counted changes" in html


def test_messages_are_escaped(page):
    html = page([{"by": "Ann", "at": at(9), "message": '"><script>alert(1)</script>'}])
    assert "<script>alert" not in html


def test_old_measurements_prompt_a_sync(page):
    assert "Sync acme/one again" in page([{"by": "Ann", "at": at(9)}])


def test_empty_repository(page):
    assert "no commits to show yet" in page([{"by": "Ann", "merge": True}])


def test_unknown_repository(tmp_path):
    client = TestClient(create_app(tmp_path / "x.db", tmp_path))
    assert client.get("/repos/9/activity").status_code == 404


TWO_REPOS = [
    {"by": "Ann", "at": at(9), "message": "first", "repo": "acme/one"},
    {"by": "Ann", "at": at(9, 10), "message": "second", "repo": "acme/two"},
    {"by": "Bob", "at": at(8), "message": "third", "repo": "acme/two"},
]


def test_one_row_per_person_across_repositories(page):
    html = page(TWO_REPOS, path="/activity")
    cells = [circles(cell) for cell in re.findall(r"<td.*?</td>", html, re.DOTALL)]
    assert [[subject for subject, _ in cell] for cell in cells if cell] == [
        ["first", "second"], ["third"]]  # fmt: skip
    assert "2 commits in 2 repositories" in html
    assert "github.com/acme/one/commit/" in html and "github.com/acme/two/commit/" in html
    assert 'data-when="acme/two · ' in html


def test_repository_filter(page):
    def subjects(query):
        return {subject for subject, _ in circles(page(TWO_REPOS, query, path="/activity"))}

    assert subjects("?repo=1") == {"first"}


@pytest.mark.parametrize("query", ["?repo=1&repo=2", "?repo=banana", "?repo=99"])
def test_several_or_unknown_repositories(page, query):
    assert len(circles(page(TWO_REPOS, query, path="/activity"))) == 3


def test_links_keep_the_chosen_repositories(page):
    html = page(TWO_REPOS, "?repo=1&repo=2", path="/activity")
    assert "/activity?repo=1&amp;repo=2&amp;bots=0&amp;days=28" in html


def test_window_ends_at_the_latest_commit_of_any_repository(page):
    commits = [{"by": "Ann", "at": at(1), "repo": "acme/one"},
               {"by": "Bob", "at": at(31), "repo": "acme/two"}]  # fmt: skip
    assert "18 Mar 2026 to 31 Mar 2026" in page(commits, path="/activity")


def test_a_commit_shared_with_a_fork_is_shown_once(db_conn):
    seed(db_conn, TWO_REPOS, {"Ann": False, "Bob": False})
    db_conn.execute("UPDATE commits SET sha = 'same' WHERE message IN ('first', 'second')")
    (ann, _) = build_grid(db_conn, ActivityFilter()).rows
    assert (ann.commits, ann.repos, ann.days[-1][0].commit.subject) == (1, 1, "first")


def test_no_repositories(tmp_path):
    response = TestClient(create_app(tmp_path / "x.db", tmp_path)).get("/activity")
    assert response.status_code == 200 and "no commits to show yet" in response.text
