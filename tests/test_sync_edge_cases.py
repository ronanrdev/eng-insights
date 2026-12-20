"""Regressions found in the add-repo-ingestion review."""

import pytest

from eng_insights import db
from eng_insights.ingestion.sync import sync_repo


@pytest.fixture
def synced(make_repo, tmp_path, db_conn):
    src = make_repo()
    src.commit({"a.txt": "1\n"})
    repo_id = db.register_repo(db_conn, str(src.path), str(tmp_path / "cache" / "x.git"))
    sync_repo(db_conn, repo_id)
    return src, repo_id


def test_default_branch_renamed(synced, db_conn):
    src, repo_id = synced
    src.git("branch", "-m", "main", "trunk")
    src.commit({"a.txt": "2\n"})

    result = sync_repo(db_conn, repo_id)

    assert (result.new_commits, result.total_commits) == (1, 2)
    assert not result.full_resync


def test_default_branch_switched_while_old_one_remains(synced, db_conn):
    src, repo_id = synced
    src.git("checkout", "-b", "trunk")
    src.commit({"a.txt": "2\n"})

    assert sync_repo(db_conn, repo_id).new_commits == 1


def test_control_characters_in_message(synced, db_conn):
    src, repo_id = synced
    src.commit({"a.txt": "2\n"}, message="odd\x1fmessage\x1ehere")

    assert sync_repo(db_conn, repo_id).new_commits == 1
    row = db_conn.execute("SELECT id, message FROM commits ORDER BY id DESC").fetchone()
    assert row["message"] == "odd\x1fmessage\x1ehere"
    files = db_conn.execute("SELECT path FROM commit_files WHERE commit_id = ?", (row["id"],))
    assert [f["path"] for f in files] == ["a.txt"]


def test_unicode_line_separator_in_filename(synced, db_conn):
    src, repo_id = synced
    src.commit({"a\u2028b.txt": "1\n"})

    assert sync_repo(db_conn, repo_id).new_commits == 1
    assert db_conn.execute(
        "SELECT COUNT(*) FROM commit_files WHERE path = ?", ("a\u2028b.txt",)
    ).fetchone()[0] == 1
