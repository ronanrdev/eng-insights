import re
import sys

import pytest
from fastapi.testclient import TestClient
from web_helpers import make_demo_db

from eng_insights import db
from eng_insights.cli import main
from eng_insights.web.app import create_app


@pytest.fixture
def demo_client(tmp_path):
    make_demo_db(tmp_path / "demo.db")
    return TestClient(create_app(tmp_path / "demo.db", tmp_path / "cache"))


def test_healthz_on_new_database(tmp_path):
    client = TestClient(create_app(tmp_path / "new.db", tmp_path / "cache"))
    assert client.get("/healthz").status_code == 200
    assert "No repositories yet" in client.get("/").text


def test_index_lists_repositories(demo_client, tmp_path):
    conn = db.connect(tmp_path / "demo.db")
    with conn:
        db.register_repo(conn, "https://github.com/a/unsynced.git", "x")
    conn.close()
    html = demo_client.get("/").text
    assert "eng-insights-demo/web-app" in html
    assert html.count("not synced yet") == 1


def test_pages_make_no_cross_origin_requests(demo_client):
    html = demo_client.get("/").text
    refs = re.findall(r"""(?:src|href)=["']([^"']+)""", html)
    assert refs
    assert all(r.startswith("/") and not r.startswith("//") for r in refs)
    css = demo_client.get("/static/app.css").text
    assert "url(" not in css and "@import" not in css


def test_chart_library_and_licence_are_served_locally(demo_client):
    assert "Chart.js v4.4" in demo_client.get("/static/vendor/chart.umd.min.js").text[:200]
    assert "MIT" in demo_client.get("/static/vendor/LICENSE.md").text


def test_demo_data_shape(tmp_path):
    for name in ("a.db", "b.db"):
        make_demo_db(tmp_path / name)
    conn, other = db.connect(tmp_path / "a.db"), db.connect(tmp_path / "b.db")

    def one(sql):
        return conn.execute(sql).fetchone()[0]

    assert one("SELECT COUNT(*) FROM repos") == 3
    assert one("SELECT COUNT(*) FROM engineers WHERE is_bot = 0") == 12
    assert one("SELECT COUNT(*) FROM engineers WHERE is_bot = 1") == 2
    assert one("SELECT COUNT(DISTINCT author_email) FROM commits") == 14
    assert one("SELECT COUNT(*) FROM commits WHERE is_merge = 1") > 0
    assert one("SELECT MAX(authored_at) FROM commits").startswith("2026-11-30")
    dump = "SELECT sha, author_email, authored_at, message FROM commits"
    assert [tuple(r) for r in conn.execute(dump)] == [tuple(r) for r in other.execute(dump)]
    conn.close()
    other.close()


def test_demo_db_command_refuses_to_overwrite(tmp_path, capsys):
    path = str(tmp_path / "demo.db")
    assert main(["demo-db", path]) == 0
    assert main(["demo-db", path]) == 1
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("host", "warns"),
    [(None, False), ("localhost", False), ("::1", False), ("0.0.0.0", True), ("10.0.0.5", True)],
)
def test_serve_warns_only_off_loopback(tmp_path, capsys, monkeypatch, host, warns):
    calls = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(kw))
    args = ["serve", "--db", str(tmp_path / "x.db"), *(["--host", host] if host else [])]
    assert main(args) == 0
    out = capsys.readouterr()
    assert ("no authentication" in out.err) is warns
    assert "http://" in out.out
    assert calls == [{"host": host or "127.0.0.1", "port": 8000}]


def test_serve_accepts_db_before_the_subcommand(tmp_path, monkeypatch):
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert main(["--db", str(tmp_path / "early.db"), "serve"]) == 0
    assert (tmp_path / "early.db").exists()


def test_serve_explains_missing_packages(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    assert main(["--db", str(tmp_path / "x.db"), "serve"]) == 1
    assert "pip install" in capsys.readouterr().err


def test_wal_is_opt_in(tmp_path):
    def mode(**kw):
        conn = db.connect(tmp_path / f"{len(kw)}.db", **kw)
        try:
            return conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()

    assert mode() == "delete"
    assert mode(wal=True) == "wal"
