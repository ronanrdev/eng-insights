import re
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient
from reports_helpers import change, seed

from eng_insights import db, identity, teams
from eng_insights.reports.team import member_stats
from eng_insights.web.app import create_app
from eng_insights.web.demo import make_demo_db

PEOPLE = {"Ann": False, "Bob": False, "Cat": False, "ci[bot]": True}


def edited(lines, recent=None, path="a.py"):
    return replace(change(path, lines), edits=(lines,), recent=recent or {})


COMMITS = [
    {"by": "Ann", "at": "2026-03-10T09:00:00+00:00",
     "files": [edited(127, {"ann@example.com": 32, "bob@example.com": 64})]},
    {"by": "Ann", "at": "2026-03-11T09:00:00+00:00", "repo": "acme/two", "files": [edited(1)]},
    {"by": "Bob", "at": "2026-03-11T09:00:00+00:00", "files": [edited(127)]},
]  # fmt: skip


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "ei.db"
    conn = db.connect(path)
    db.init_schema(conn)
    seed(conn, COMMITS, PEOPLE)
    conn.close()
    return TestClient(create_app(path, tmp_path), follow_redirects=False)


def create(client, name="Core", members=(1, 2, 3)):
    url = client.post("/admin/teams", data={"name": name}).headers["location"]
    response = client.post(url, data={"name": name, "member": list(members)})
    assert response.status_code == 303
    return url


def checked(html):
    return {int(n) for n in re.findall(r'value="(\d+)" checked', html)}


# Admin


def test_create_a_team_and_choose_members(client):
    url = create(client, members=(1, 3))
    assert url == "/admin/teams/1"
    assert checked(client.get(url).text) == {1, 3}
    assert "Core" in client.get("/admin/teams").text and "2 people" in client.get("/admin/teams").text


def test_rename_and_remove_members(client):
    url = create(client)
    client.post(url, data={"name": "Platform"})
    assert checked(client.get(url).text) == set()
    assert "Platform" in client.get("/admin/teams").text


@pytest.mark.parametrize("name", ["", "   ", "core", " CORE ", "x" * 81])
def test_unusable_names_are_refused_and_nothing_changes(client, name):
    create(client)
    response = client.post("/admin/teams", data={"name": name})
    assert response.status_code == 400 and 'aria-invalid="true"' in response.text
    assert client.get("/admin/teams").text.count('<li class="card">') == 1


def test_a_refused_rename_keeps_the_choices_on_screen(client):
    create(client)
    other = create(client, "Other", members=())
    response = client.post(other, data={"name": "Core", "member": [2]})
    assert response.status_code == 400 and checked(response.text) == {2}
    assert checked(client.get(other).text) == set()


def test_unknown_people_are_skipped(client):
    assert checked(client.get(create(client, members=(1, 999))).text) == {1}


def test_bots_are_not_offered(client):
    assert "ci[bot]" not in client.get(create(client)).text


def test_delete_keeps_people(client):
    url = create(client)
    assert client.post(f"{url}/delete").headers["location"] == "/admin/teams"
    assert client.get(url).status_code == 404
    assert checked(client.get(create(client, "New", members=(1,))).text) == {1}


@pytest.mark.parametrize("path", ["/admin/teams", "/admin/teams/1", "/admin/teams/1/delete"])
def test_other_sites_cannot_submit_forms(client, path):
    create(client)
    response = client.post(path, data={"name": "x"}, headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert "Core" in client.get("/admin/teams").text


def test_unknown_team(client):
    for path in ("/admin/teams/9", "/teams/9", "/api/teams/9/scatter", f"/teams/{2**70}"):
        assert client.get(path).status_code == 404


def test_merging_people_keeps_team_membership(db_conn):
    ids = seed(db_conn, COMMITS, PEOPLE)
    team_id = teams.create_team(db_conn, "Core")
    teams.update_team(db_conn, team_id, "Core", [ids["Bob"]])
    identity.merge_engineers(db_conn, ids["Ann"], ids["Bob"])
    assert [m["id"] for m in teams.team_members(db_conn, team_id)] == [ids["Ann"]]


# Numbers


def stats(conn, commits):
    ids = seed(conn, commits, PEOPLE)
    team_id = teams.create_team(conn, "Core")
    teams.update_team(conn, team_id, "Core", ids.values())
    members, unmeasured = member_stats(
        conn, teams.team_members(conn, team_id), date(2026, 3, 1), date(2026, 4, 1)
    )
    return {m.name: m for m in members}, unmeasured


def test_stats_cover_every_repository_and_only_own_rework(db_conn):
    members, unmeasured = stats(db_conn, COMMITS)
    ann = members["Ann"]
    assert (ann.commits, ann.active_days, ann.impact, ann.typical_impact) == (2, 2, 8, 4)
    assert ann.rework == 25  # 32 of 128 lines; the 64 lines by Bob do not count
    assert members["Bob"].rework == 0
    assert (members["Cat"].commits, members["Cat"].impact, members["Cat"].rework) == (0, None, None)
    assert unmeasured is False


def test_one_commit_counts_for_at_most_100(db_conn):
    files = [edited(1000, path=f"{n}.py") for n in range(50)]
    members, _ = stats(db_conn, [{"by": "Ann", "at": COMMITS[0]["at"], "files": files}])
    assert members["Ann"].impact == 100


def test_unmeasured_commits_are_left_out_of_rework(db_conn):
    old = {"by": "Ann", "at": COMMITS[0]["at"], "files": [change("z.py", 50)]}
    members, unmeasured = stats(db_conn, [*COMMITS, old])
    assert (members["Ann"].rework, unmeasured) == (25, True)


def test_rework_follows_merged_emails(db_conn):
    commit = {"by": "Ann", "at": COMMITS[0]["at"], "files": [edited(100, {"old@example.com": 50})]}
    ids = seed(db_conn, [commit], {"Ann": False})
    db_conn.execute("INSERT INTO engineer_emails VALUES ('old@example.com', ?)", (ids["Ann"],))
    row = db_conn.execute("SELECT id, display_name FROM engineers").fetchall()
    ((ann,), _) = member_stats(db_conn, row, date(2026, 3, 1), date(2026, 4, 1))
    assert ann.rework == 50


# Team view


def test_scatter_defaults_to_impact_and_rework(client):
    create(client)
    body = client.get("/api/teams/1/scatter").json()
    assert (body["x"]["key"], body["x"]["better"]) == ("impact", "high")
    assert (body["y"]["key"], body["y"]["better"]) == ("rework", "low")
    assert (body["x"]["median"], body["y"]["median"]) == (7.5, 12.5)
    assert [(m["name"], m["x"], m["y"]) for m in body["members"]] == [("Ann", 8, 25), ("Bob", 7, 0)]


def test_team_page_lists_everyone_and_names_the_good_corner(client):
    create(client)
    html = client.get("/teams/1").text
    assert "<strong>High impact, low rework</strong>" in html
    assert all(name in html for name in ("Ann", "Bob", "Cat"))
    assert "12 Dec 2025 to 11 Mar 2026" in html


def test_axes_can_be_chosen(client):
    create(client)
    body = client.get("/api/teams/1/scatter?x=commits&y=active_days").json()
    assert [(m["x"], m["y"]) for m in body["members"]] == [(2, 2), (1, 1)]
    assert "High commit count, high active days" in client.get("/teams/1?x=commits&y=active_days").text


@pytest.mark.parametrize(
    ("query", "axes"),
    [("x=banana&y=banana&days=banana", ("impact", "rework")), ("x=rework", ("rework", "impact")),
     ("x=impact&y=impact", ("impact", "rework"))],
)  # fmt: skip
def test_unusable_choices_fall_back(client, query, axes):
    create(client)
    body = client.get(f"/api/teams/1/scatter?{query}").json()
    assert (body["x"]["key"], body["y"]["key"]) == axes


def test_empty_states(client, tmp_path):
    assert "There are no teams yet" in client.get("/teams").text
    create(client, members=())
    assert client.get("/teams").headers["location"] == "/teams/1"
    assert "no members yet" in client.get("/teams/1").text
    create(client, "Quiet", members=(3,))
    assert "Nobody in this team committed" in client.get("/teams/2").text
    empty = TestClient(create_app(tmp_path / "empty.db", tmp_path), follow_redirects=False)
    create(empty, members=())
    assert empty.get("/teams/1").status_code == 200
    assert empty.get("/api/teams/1/scatter").json()["members"] == []


def test_names_are_escaped(client):
    create(client, "<script>alert(1)</script>")
    for path in ("/admin/teams", "/admin/teams/1", "/teams/1"):
        assert "<script>alert" not in client.get(path).text


def test_demo_has_teams(tmp_path):
    make_demo_db(tmp_path / "demo.db")
    client = TestClient(create_app(tmp_path / "demo.db", tmp_path))
    assert len(client.get("/api/teams/1/scatter").json()["members"]) == 7


@pytest.mark.parametrize(("lines", "rework"), [(99, None), (100, 10)])
def test_rework_needs_enough_code(db_conn, lines, rework):
    commit = {"by": "Ann", "at": COMMITS[0]["at"], "files": [edited(lines, {"ann@example.com": 10})]}
    members, _ = stats(db_conn, [commit])
    assert members["Ann"].rework == rework


@pytest.fixture
def small_client(tmp_path):
    """Ann has plenty of code, Bob only a little."""
    path = tmp_path / "small.db"
    conn = db.connect(path)
    db.init_schema(conn)
    seed(conn, [*COMMITS[:2], {**COMMITS[2], "files": [edited(5)]}], PEOPLE)
    conn.close()
    return TestClient(create_app(path, tmp_path), follow_redirects=False)


def test_people_with_little_code_are_named_below_the_rework_graph(small_client):
    create(small_client)
    body = small_client.get("/api/teams/1/scatter").json()
    assert [m["name"] for m in body["members"]] == ["Ann"]
    assert "Not on the graph: Bob." in small_client.get("/teams/1").text


def test_little_code_does_not_matter_for_other_measures(small_client):
    create(small_client)
    body = small_client.get("/api/teams/1/scatter?x=impact&y=commits").json()
    assert [m["name"] for m in body["members"]] == ["Ann", "Bob"]
    assert "Not on the graph" not in small_client.get("/teams/1?x=impact&y=commits").text


def test_nobody_has_enough_code(small_client):
    create(small_client, members=(2,))
    html = small_client.get("/teams/1").text
    assert "changed enough code" in html and "<canvas" not in html


def test_skewed_measures_are_spread_out_unless_asked_not_to(client):
    create(client)

    def logarithmic(query):
        body = client.get(f"/api/teams/1/scatter?{query}").json()
        return body["x"]["logarithmic"], body["y"]["logarithmic"]

    assert logarithmic("") == logarithmic("scale=banana") == (True, False)
    assert logarithmic("x=commits&y=impact") == (True, True)
    assert logarithmic("scale=even") == (False, False)
    page = client.get("/teams/1?scale=even").text
    assert 'name="scale" value="even"' in page
    assert "spread out:" in client.get("/teams/1").text and "spread out:" not in page
