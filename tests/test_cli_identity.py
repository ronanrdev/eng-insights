import pytest

from eng_insights.cli import main


@pytest.fixture
def run(make_repo, tmp_path, capsys):
    """Sync a repository by two authors, then return a function that runs a command."""
    src = make_repo()
    src.commit({"a.py": "1\n"}, author=("Alice Lee", "alice@example.com"))
    src.commit({"a.py": "2\n"}, author=("Alice Lee", "alice@example.com"))
    src.commit({"b.py": "1\n"}, author=("Bob", "bob@example.com"))
    common = ["--db", str(tmp_path / "ei.db"), "--cache-dir", str(tmp_path / "cache")]

    def _run(*argv):
        code = main([*common, *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    _run("add-repo", str(src.path))
    _run.sync_output = _run("sync")[1]
    return _run


def test_sync_runs_discovery(run):
    assert "2 new engineers" in run.sync_output
    assert "0 new engineers" in run("discover")[1]


def test_list(run):
    header, alice, bob = run("engineers", "list")[1].splitlines()
    assert header.split() == ["id", "name", "bot", "commits", "emails"]
    assert alice.split() == ["1", "Alice", "Lee", "2", "alice@example.com"]
    assert bob.split()[-2:] == ["1", "bob@example.com"]


def test_merge_unmerge_rename_and_bot_flag(run):
    assert run("engineers", "merge", "1", "2")[0] == 0
    assert "alice@example.com, bob@example.com" in run("engineers", "list")[1]
    assert run("engineers", "unmerge", "bob@example.com")[0] == 0
    assert run("engineers", "rename", "1", "Alice Example")[0] == 0
    assert run("engineers", "mark-bot", "1")[0] == 0
    assert "Alice Example  bot" in run("engineers", "list")[1]
    assert run("engineers", "unmark-bot", "1")[0] == 0
    assert "Alice Example  bot" not in run("engineers", "list")[1]


def test_errors_exit_non_zero(run):
    code, _, err = run("engineers", "merge", "1", "99")
    assert code == 1
    assert "99" in err


def test_report_works_after_sync(run):
    code, out, _ = run("report", "leaderboard")
    assert code == 0
    assert out.splitlines()[1].startswith("Alice Lee")
