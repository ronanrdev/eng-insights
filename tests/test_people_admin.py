import re

import pytest
from fastapi.testclient import TestClient
from reports_helpers import seed

from eng_insights import db, identity, teams
from eng_insights.web.app import create_app

AT = "2026-03-10T09:00:00+00:00"
COMMITS = [{"by": name, "at": AT, "message": f"by {name}"} for name in ("Ann", "Ann", "Annie", "Bob")]


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "ei.db"
    conn = db.connect(path)
    db.init_schema(conn)
    ids = seed(conn, COMMITS, {"Ann": False, "Annie": False, "Bob": False})
    assert ids == {"Ann": 1, "Annie": 2, "Bob": 3}
    with conn:
        for name, members in (("Core", [2]), ("Empty", [])):
            teams.update_team(conn, teams.create_team(conn, name), name, members)
    conn.close()
    return path


@pytest.fixture
def client(path, tmp_path):
    return TestClient(create_app(path, tmp_path), follow_redirects=False)


def people(path):
    conn = db.connect(path)
    try:
        return {p["display_name"]: (p["commit_count"], p["emails"]) for p in identity.list_engineers(conn)}
    finally:
        conn.close()


def subjects(html):
    return re.findall(r'data-subject="(.*?)"', html)


def test_confirm_page_defaults_to_the_most_active(client):
    html = client.get("/admin/people/merge?person=2&person=1").text
    assert re.findall(r'name="keep" value="(\d)" (checked)?', html) == [("1", "checked"), ("2", "")]
    assert "Bob" not in html


def test_join_combines_commits_emails_and_teams(client, path):
    response = client.post("/admin/people/merge", data={"keep": 1, "person": [1, 2]})
    assert response.headers["location"] == "/admin/people#person-1"
    assert people(path)["Ann"] == (3, "ann@example.com, annie@example.com")
    assert "Annie" not in people(path)
    assert 'value="1" checked' in client.get("/admin/teams/1").text


@pytest.mark.parametrize("query", ["", "?person=1", "?person=1&person=1", "?person=1&person=banana"])
def test_joining_needs_two_people(client, query):
    response = client.get(f"/admin/people/merge{query}")
    assert response.status_code == 400 and "at least two" in response.text


@pytest.mark.parametrize("data", [{"keep": 1, "person": [1, 2, 99]}, {"keep": 99, "person": [1, 2]},
                                  {"keep": 1, "person": [2, 2**70]}])  # fmt: skip
def test_a_missing_person_changes_nothing(client, path, data):
    before = people(path)
    response = client.post("/admin/people/merge", data=data)
    assert response.status_code == 400 and "Nothing changed" in response.text
    assert people(path) == before


def test_separate_an_email(client, path):
    client.post("/admin/people/merge", data={"keep": 1, "person": [1, 2]})
    assert "Separate annie@example.com" in client.get("/admin/people").text
    response = client.post("/admin/people/split", data={"email": "annie@example.com"})
    assert response.status_code == 303
    assert people(path)["Annie"] == (1, "annie@example.com")


@pytest.mark.parametrize("email", ["bob@example.com", "nobody@example.com", ""])
def test_an_only_or_unknown_email_cannot_be_separated(client, path, email):
    before = people(path)
    assert client.post("/admin/people/split", data={"email": email}).status_code == 400
    assert people(path) == before


def test_rename(client, path):
    client.post("/admin/people/rename", data={"person": 2, "name": " Annie  Lee "})
    assert people(path)["Annie Lee"] == (1, "annie@example.com")


@pytest.mark.parametrize("data", [{"person": 2, "name": " "}, {"person": 99, "name": "X"}])
def test_unusable_renames_change_nothing(client, path, data):
    before = people(path)
    assert client.post("/admin/people/rename", data=data).status_code == 400
    assert people(path) == before


@pytest.mark.parametrize("action", ["merge", "split", "rename"])
def test_other_sites_cannot_submit_forms(client, path, action):
    before = people(path)
    person = 1 if action == "rename" else [1, 2]
    data = {"keep": 1, "person": person, "email": "ann@example.com", "name": "X"}
    headers = {"origin": "https://evil.example"}
    assert client.post(f"/admin/people/{action}", data=data, headers=headers).status_code == 403
    assert people(path) == before


def test_no_people(tmp_path):
    client = TestClient(create_app(tmp_path / "empty.db", tmp_path))
    assert "nobody here yet" in client.get("/admin/people").text


def test_activity_can_show_one_team(client):
    html = client.get("/activity?team=1").text
    assert subjects(html) == ["by Annie"]
    assert "team=1&amp;days=28" in html
    assert len(subjects(client.get("/activity").text)) == 4


def test_team_filter_combines_with_repositories(client):
    assert subjects(client.get("/activity?team=1&repo=1").text) == ["by Annie"]


def test_empty_and_unknown_teams(client):
    assert "choose other filters" in client.get("/activity?team=2").text
    assert len(subjects(client.get("/activity?team=99").text)) == 4
