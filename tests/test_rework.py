from datetime import UTC, datetime, timedelta

import pytest

from eng_insights import db
from eng_insights.ingestion import rework
from eng_insights.ingestion.gitlog import read_commits
from eng_insights.ingestion.sync import sync_repo

ANN = ("Ann", "Ann@Example.com")
BOB = ("Bob", "bob@example.com")
START = datetime(2026, 3, 1, 12, tzinfo=UTC)
BODY = "".join(f"line {n}\n" for n in range(10))


def day(n):
    return START + timedelta(days=n)


def recent(repo):
    """The newest commit's recent lines, by path."""
    return {f.path: f.recent for f in rework.measure_recent(repo.path, read_commits(repo.path))[0].files}


@pytest.mark.parametrize(("age", "expected"), [(1, 2), (21, 2), (22, 0)])
def test_only_lines_from_the_last_21_days_are_recent(make_repo, age, expected):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    r.commit({"a.py": BODY.replace("line 2\n", "x\n").replace("line 7\n", "")}, author=ANN, when=day(age))
    assert sum(recent(r)["a.py"].values()) == expected


def test_lines_belong_to_whoever_wrote_them(make_repo):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    r.commit({"a.py": BODY + "bob\n"}, author=BOB, when=day(1))
    r.commit({"a.py": "new\n"}, author=ANN, when=day(2))
    assert recent(r) == {"a.py": {"ann@example.com": 10, "bob@example.com": 1}}


def test_new_lines_are_not_rework(make_repo):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    r.commit({"a.py": BODY + "more\n", "b.py": "b\n"}, author=ANN, when=day(1))
    assert recent(r) == {"a.py": {}, "b.py": {}}


def test_lines_are_followed_through_a_rename(make_repo):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    r.rename("a.py", "b.py", author=BOB, when=day(1))
    r.commit({"b.py": BODY.replace("line 3\n", "x\n")}, author=ANN, when=day(2))
    assert recent(r) == {"b.py": {"ann@example.com": 1}}


def test_generated_files_are_skipped(make_repo):
    r = make_repo()
    r.commit({"uv.lock": BODY}, author=ANN, when=day(0))
    r.commit({"uv.lock": "x\n"}, author=ANN, when=day(1))
    assert recent(r) == {"uv.lock": {}}


def test_an_incremental_sync_sees_lines_from_earlier_syncs(make_repo, db_conn, tmp_path):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    repo_id = db.register_repo(db_conn, str(r.path), str(tmp_path / "clone.git"))
    sync_repo(db_conn, repo_id)
    r.commit({"a.py": BODY.replace("line 3\n", "x\n")}, author=ANN, when=day(1))
    sync_repo(db_conn, repo_id)
    stored = [row["recent"] for row in db_conn.execute("SELECT recent FROM commit_files ORDER BY id")]
    assert stored == ["{}", '{"ann@example.com": 1}']


def test_sync_measures_commits_stored_by_an_older_version(make_repo, db_conn, tmp_path):
    r = make_repo()
    r.commit({"a.py": BODY}, author=ANN, when=day(0))
    r.commit({"a.py": "x\n"}, author=ANN, when=day(1))
    repo_id = db.register_repo(db_conn, str(r.path), str(tmp_path / "clone.git"))
    sync_repo(db_conn, repo_id)
    with db_conn:
        db_conn.execute("UPDATE commit_files SET recent = NULL")
    assert sync_repo(db_conn, repo_id).new_commits == 0
    assert not db.has_unmeasured_files(db_conn, repo_id)
    total = db_conn.execute("SELECT COUNT(*) FROM commit_files WHERE recent = ?", ('{"ann@example.com": 10}',))
    assert total.fetchone()[0] == 1
