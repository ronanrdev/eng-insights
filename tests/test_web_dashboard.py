import re
from datetime import date, timedelta
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from reports_helpers import seed
from web_helpers import make_demo_db

from eng_insights import db
from eng_insights.web import routes_pages
from eng_insights.web.app import create_app


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    path = tmp_path_factory.mktemp("demo") / "demo.db"
    make_demo_db(path)
    return TestClient(create_app(path, path.parent / "cache"))


@pytest.fixture
def make_client(tmp_path):
    """A client over a database seeded with the given commits and engineers."""

    def make(commits=(), engineers=None, synced=True):
        path = tmp_path / "ei.db"
        conn = db.connect(path)
        db.init_schema(conn)
        seed(conn, list(commits), engineers or {})
        if synced:
            with conn:
                for repo in db.list_repos(conn):
                    db.mark_synced(conn, repo["id"], "abc")
        conn.close()
        return TestClient(create_app(path, tmp_path / "cache"), follow_redirects=False)

    return make


@pytest.fixture
def fake_sync(monkeypatch):
    """Record which repositories would be synced instead of cloning them."""
    calls = []
    monkeypatch.setattr(routes_pages, "start_sync", lambda syncs, path, repo_id: calls.append(repo_id))
    return calls


def table_rows(html):
    return re.findall(r"<tr>\s*<th scope=\"row\">(.*?)</tr>", html, re.DOTALL)


def repos(client):
    conn = db.connect(client.app.state.db_path)
    try:
        return [r["url"] for r in db.list_repos(conn)]
    finally:
        conn.close()


# JSON contract


def test_overview_shape(demo):
    body = demo.get("/api/repos/1/overview").json()
    assert set(body) == {"repo", "commits", "contributors", "first_commit", "last_commit",
                         "bot_commits_excluded", "since", "until"}  # fmt: skip
    assert set(body["repo"]) == {"id", "name", "url", "last_synced_at", "sync_state"}
    assert (body["since"], body["until"]) == ("2026-09-02", "2026-12-01")


def test_series_is_top_eight_plus_other_and_adds_up(demo):
    body = demo.get("/api/repos/1/series?range=all").json()
    assert len(body["series"]) == 8
    groups = [*body["series"], body["other"]]
    for key in ("commits", "lines"):
        assert {len(g[key]) for g in groups} == {len(body["periods"])}
    starts = [date.fromisoformat(p) for p in body["periods"]]
    assert all(b - a == timedelta(days=7) for a, b in pairwise(starts))
    total = demo.get("/api/repos/1/overview?range=all").json()["commits"]
    assert sum(sum(g["commits"]) for g in groups) == total


def test_series_has_no_other_for_small_teams(demo):
    body = demo.get("/api/repos/3/series?range=all").json()
    assert len(body["series"]) == 3
    assert body["other"] is None


def test_leaderboard_and_recent_shapes(demo):
    board = demo.get("/api/repos/1/leaderboard?sort=lines&limit=4").json()
    assert (board["sort"], len(board["rows"])) == ("lines", 4)
    assert {"engineer_id", "name", "commits", "lines_added", "lines_deleted", "files_touched",
            "active_days", "median_size", "p90_size"} <= set(board["rows"][0])  # fmt: skip
    lines = [r["lines_added"] + r["lines_deleted"] for r in board["rows"]]
    assert lines == sorted(lines, reverse=True)

    commits = demo.get("/api/repos/1/recent").json()["commits"]
    assert set(commits[0]) == {"sha", "engineer_id", "engineer", "authored_at", "subject",
                               "lines_added", "lines_deleted", "files_touched"}  # fmt: skip
    assert commits[0]["authored_at"] > commits[-1]["authored_at"] >= "2026-11-17"


def test_contributor_series_matches_the_dashboard(demo):
    for named in demo.get("/api/repos/1/series").json()["series"]:
        own = demo.get(f"/api/repos/1/engineers/{named['engineer_id']}/series").json()
        assert own["other"] is None
        assert own["series"] == [named]


@pytest.mark.parametrize(
    "path",
    ["/api/repos/999/overview", "/api/repos/999/series", "/api/repos/999/leaderboard",
     "/api/repos/999/recent", f"/api/repos/{10**30}/overview"],
)  # fmt: skip
def test_unknown_repository_is_a_json_404(demo, path):
    response = demo.get(path)
    assert response.status_code == 404
    assert response.json() == {"error": "repository not found"}


def test_range_is_anchored_to_the_latest_commit(make_client):
    client = make_client([{"by": "A", "at": "2025-03-10T10:00:00+00:00"}], {"A": False})
    body = client.get("/api/repos/1/overview?range=14d").json()
    assert (body["since"], body["until"]) == ("2025-02-25", "2025-03-11")
    assert "25 Feb 2025 to 10 Mar 2025" in client.get("/repos/1?range=14d").text


def test_invalid_parameters_use_defaults(demo):
    for path in ("/api/repos/1/series", "/api/repos/1/leaderboard", "/api/repos/1/recent"):
        odd = demo.get(f"{path}?range=banana&bots=x&sort=x&top=x&limit=x&days=x")
        assert odd.json() == demo.get(path).json()


# Colours


def slots(client, query):
    body = client.get(f"/api/repos/1/series?{query}").json()
    return {s["name"]: s["color_slot"] for s in body["series"]}


def test_colours_never_collide_and_the_all_time_top_eight_keep_theirs(demo):
    home = slots(demo, "range=all&bots=1")
    assert sorted(home.values()) == list(range(1, 9))
    for query in ("range=14d", "range=90d", "range=1y", "range=all", "range=14d&bots=1"):
        here = slots(demo, query)
        assert len(set(here.values())) == len(here)
        assert all(here[name] == home[name] for name in here.keys() & home.keys())


# Pages


def test_dashboard_content(demo):
    html = demo.get("/repos/3?range=all").text
    rows = table_rows(html)
    assert len(rows) == 3
    assert all(row.count("<td>") == 7 for row in rows)
    assert 'data-series-url="/api/repos/3/series?range=all' in html
    assert "Recent commits" in html
    caption = re.search(r"<caption>(.*?)</caption>", html, re.DOTALL)[1]
    assert all(word in caption for word in ("Merge commits", "bots", "Generated", "binary"))


def test_bots_toggle(demo):
    assert "dependabot" not in demo.get("/repos/1?range=all").text
    html = demo.get("/repos/1?range=all&bots=1").text
    assert "dependabot" in html
    assert re.search(r"Bot commits excluded</dt><dd>0<", html)


def test_sort_and_links_keep_filters(demo):
    html = demo.get("/repos/1?range=1y&bots=1&sort=lines").text
    board = demo.get("/api/repos/1/leaderboard?range=1y&bots=1&sort=lines").json()["rows"]
    shown = [re.search(r'">([^<]+)</a>', row)[1] for row in table_rows(html)]
    assert shown == [r["name"] for r in board]
    assert "/repos/1?range=14d&amp;bots=1&amp;sort=lines" in html
    assert re.search(r"/repos/1/engineers/\d+\?range=1y&amp;bots=1", html)


def test_contributor_page(demo):
    html = demo.get("/repos/1/engineers/1?range=all").text
    assert "<h1>Ada Moreno</h1>" in html
    assert "/api/repos/1/engineers/1/series?range=all" in html
    assert table_rows(html)


def test_contributor_without_commits_in_range(make_client):
    commits = [
        {"by": "A", "at": "2024-01-01T10:00:00+00:00"},
        {"by": "B", "at": "2026-01-01T10:00:00+00:00"},
    ]
    client = make_client(commits, {"A": False, "B": False})
    response = client.get("/repos/1/engineers/1")
    assert response.status_code == 200
    assert "no commits in this range" in response.text
    body = client.get("/api/repos/1/engineers/1/series").json()
    assert body["series"][0]["name"] == "A"
    assert set(body["series"][0]["commits"]) == {0}


@pytest.mark.parametrize(
    "path", ["/repos/999", "/repos/1/engineers/999", "/repos/3/engineers/12", "/repos/abc"]
)
def test_unknown_pages_are_friendly_404s(demo, path):
    response = demo.get(path)
    assert response.status_code == 404
    assert "Page not found" in response.text


def test_pages_load_nothing_from_other_domains(demo):
    for path in ("/", "/repos/1", "/repos/1/engineers/1"):
        html = demo.get(path).text
        refs = re.findall(r"<(?:script|link|img)[^>]+(?:src|href)=\"([^\"]+)", html)
        assert refs
        assert all(re.match(r"/(?!/)", ref) for ref in refs)


def test_names_and_subjects_are_escaped(make_client):
    evil = "<script>alert(1)</script>"
    client = make_client(
        [{"by": evil, "message": evil, "email": f"{evil}@example.com"}], {evil: False}
    )
    for path in ("/repos/1", "/repos/1/engineers/1"):
        html = client.get(path).text
        assert evil not in html
        assert "&lt;script&gt;" in html


# Sync states


def test_not_synced(make_client):
    client = make_client()
    conn = db.connect(client.app.state.db_path)
    with conn:
        db.register_repo(conn, "https://github.com/a/b.git", "x")
    conn.close()
    html = client.get("/repos/1").text
    assert "<button>Sync</button>" in html
    assert "<canvas" not in html
    assert "not synced yet" in client.get("/").text


def test_commits_not_matched_to_people(make_client):
    html = make_client([{"by": "Nobody"}]).get("/repos/1").text
    assert "have not been matched to people" in html
    assert "<canvas" not in html


def test_running_and_failed_syncs(make_client):
    client = make_client([{"by": "A"}], {"A": False})
    syncs = client.app.state.syncs
    syncs.try_start(1)
    html = client.get("/repos/1").text
    assert "Syncing…" in html
    assert 'http-equiv="refresh"' in html
    syncs.finish(1, "repository does not exist")
    html = client.get("/repos/1").text
    assert "repository does not exist" in html
    assert "<button>Retry</button>" in html
    assert 'http-equiv="refresh"' not in html


# Adding repositories


def test_add_repository_then_submit_it_again(make_client, fake_sync):
    client = make_client()
    for url in (" https://github.com/Pallets/Click/ ", "https://github.com/pallets/click"):
        response = client.post("/repos", data={"url": url})
        assert response.status_code == 303
        assert response.headers["location"] == "/repos/1"
    assert repos(client) == ["https://github.com/pallets/click.git"]
    assert fake_sync


def test_adding_an_already_synced_repository_does_not_sync(make_client, fake_sync):
    client = make_client([{"by": "A", "repo": "a/b"}], {"A": False})
    assert client.post("/repos", data={"url": "https://github.com/a/b"}).status_code == 303
    assert fake_sync == []
    assert client.post("/repos/1/sync").headers["location"] == "/repos/1"
    assert fake_sync == [1]


@pytest.mark.parametrize(
    "url", ["", "file:///etc", "git@github.com:a/b.git", "https://me:ghp_SECRET@github.com/a/b"]
)
def test_invalid_urls_show_the_form_again(make_client, fake_sync, url):
    client = make_client()
    response = client.post("/repos", data={"url": url})
    assert response.status_code == 400
    assert "Enter a GitHub repository URL" in response.text
    assert "ghp_SECRET" not in response.text
    assert repos(client) == []
    assert fake_sync == []


def test_forms_from_other_sites_are_refused(make_client, fake_sync):
    client = make_client()
    data = {"url": "https://github.com/a/b"}
    evil = client.post("/repos", data=data, headers={"origin": "https://evil.example"})
    assert evil.status_code == 403
    assert repos(client) == []
    assert client.post("/repos", data=data, headers={"origin": "http://testserver"}).is_redirect


# Long ranges


@pytest.mark.parametrize(("first", "period"), [("2024-01-02", "week"), ("2024-01-01", "month")])
def test_ranges_over_730_days_use_months(make_client, first, period):
    commits = [{"by": "A", "at": f"{d}T10:00:00+00:00"} for d in (first, "2025-12-31")]
    client = make_client(commits, {"A": False})
    for path in ("series", "engineers/1/series"):
        body = client.get(f"/api/repos/1/{path}?range=all").json()
        assert body["period"] == period
        assert sum(body["series"][0]["commits"]) == 2
    for page in ("/repos/1", "/repos/1/engineers/1"):
        assert f"Commits per {period}" in client.get(f"{page}?range=all").text
