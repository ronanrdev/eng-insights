import argparse

import pytest
from reports_helpers import seed

from eng_insights import db
from eng_insights.ingestion.sync import sync_repo
from eng_insights.report_cli import add_report_parser, run_report


def run(conn, *argv):
    parser = argparse.ArgumentParser()
    add_report_parser(parser.add_subparsers(dest="command"))
    return run_report(parser.parse_args(["report", *argv]), conn)


@pytest.fixture
def synced(make_repo, tmp_path, db_conn):
    """A real git repository, synced, with its two authors mapped to engineers."""
    src = make_repo()
    src.commit({"a.py": "1\n2\n"}, message="Add a\n\nDetails", author=("Alice", "alice@example.com"))
    src.commit({"b.py": "1\n"}, author=("Alice", "alice@example.com"))
    src.commit({"c.py": "1\n"}, message="Add c", author=("Bob", "bob@example.com"))
    with db_conn:
        repo_id = db.register_repo(db_conn, str(src.path), str(tmp_path / "x.git"))
    sync_repo(db_conn, repo_id)
    seed(db_conn, [], {"Alice": False, "Bob": False})
    return str(src.path)


def test_leaderboard(synced, db_conn, capsys):
    assert run(db_conn, "leaderboard", "--repo", synced) == 0
    header, alice, bob = capsys.readouterr().out.splitlines()
    for column in ("commits", "added", "deleted", "files", "active days", "median", "p90"):
        assert column in header
    assert alice.split() == ["Alice", "2", "3", "0", "2", "1", "1.5", "2", "2026-01-05", "2026-01-05"]
    assert bob.startswith("Bob")


def test_weekly(synced, db_conn, capsys):
    assert run(db_conn, "weekly") == 0
    assert "2026-01-05  Alice" in capsys.readouterr().out


def test_recent(synced, db_conn, capsys):
    assert run(db_conn, "recent", "--days", "100000") == 0
    lines = capsys.readouterr().out.splitlines()
    assert "Add c" in lines[1]
    assert lines[3].endswith("Add a")


def test_empty_range(synced, db_conn, capsys):
    assert run(db_conn, "leaderboard", "--since", "2030-01-01") == 0
    assert "no matching commits" in capsys.readouterr().out


def test_unknown_repository(synced, db_conn, capsys):
    assert run(db_conn, "leaderboard", "--repo", "https://nope.example/x") == 1
    assert "https://nope.example/x" in capsys.readouterr().err
