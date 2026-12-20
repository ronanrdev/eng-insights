import sys
import threading
import types

import pytest

from eng_insights import db
from eng_insights.web import sync as web_sync
from eng_insights.web.sync import SyncRegistry, start_sync


@pytest.fixture
def registered(make_repo, tmp_path):
    src = make_repo()
    src.commit({"a.txt": "1\n"})
    path = tmp_path / "ei.db"
    conn = db.connect(path)
    db.init_schema(conn)
    with conn:
        repo_id = db.register_repo(conn, str(src.path), str(tmp_path / "cache" / "x.git"))
    yield path, conn, repo_id
    conn.close()


def test_successful_sync_without_discovery(registered, monkeypatch):
    monkeypatch.delitem(sys.modules, "eng_insights.identity", raising=False)
    path, conn, repo_id = registered
    registry = SyncRegistry()
    assert registry.get(repo_id).state == "idle"

    start_sync(registry, path, repo_id).join(30)

    status = registry.get(repo_id)
    assert (status.state, status.error) == ("done", None)
    assert status.started_at <= status.finished_at
    assert db.count_commits(conn, repo_id) == 1


def test_discovery_runs_and_is_committed(registered, monkeypatch):
    path, conn, repo_id = registered
    fake = types.ModuleType("eng_insights.identity")
    fake.discover_engineers = lambda c: c.execute("UPDATE repos SET name = 'discovered'")
    monkeypatch.setitem(sys.modules, "eng_insights.identity", fake)
    registry = SyncRegistry()

    start_sync(registry, path, repo_id).join(30)

    assert registry.get(repo_id).state == "done"
    assert db.get_repo(conn, repo_id)["name"] == "discovered"


def test_only_one_sync_per_repository(registered, monkeypatch):
    path, _, repo_id = registered
    release = threading.Event()
    monkeypatch.setattr(web_sync, "sync_repo", lambda *a: release.wait(30))
    registry = SyncRegistry()

    first = start_sync(registry, path, repo_id)
    try:
        assert registry.get(repo_id).state == "running"
        assert start_sync(registry, path, repo_id) is None
        assert registry.try_start(repo_id + 1)
    finally:
        release.set()
        first.join(30)
    assert registry.get(repo_id).state == "done"


def test_errors_are_redacted_and_a_retry_clears_them(registered, monkeypatch):
    path, _, repo_id = registered
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_SECRET")

    def fail(*args):
        raise RuntimeError("clone failed with ghp_SECRET")

    registry = SyncRegistry()
    with monkeypatch.context() as m:
        m.setattr(web_sync, "sync_repo", fail)
        start_sync(registry, path, repo_id).join(30)
    assert registry.get(repo_id).state == "error"
    assert registry.get(repo_id).error == "clone failed with ***"

    start_sync(registry, path, repo_id).join(30)
    assert registry.get(repo_id).state == "done"
    assert registry.get(repo_id).error is None
