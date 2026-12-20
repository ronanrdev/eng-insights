import sqlite3

import pytest

from eng_insights import db
from eng_insights.git import GitError
from eng_insights.ingestion.gitlog import edits_of, parse_hunks, read_commits, read_hunks
from eng_insights.ingestion.sync import sync_repo

LINES = [f"line {n}\n" for n in range(40)]


def changed(**replacements):
    lines = list(LINES)
    for key, text in replacements.items():
        lines[int(key[1:])] = text
    return "".join(lines)


def edits(repo, rev="HEAD"):
    commit = next(c for c in read_commits(repo.path, rev))
    return {f.path: f.edits for f in commit.files}


def test_nearby_changes_are_one_edit_and_distant_ones_are_separate(make_repo):
    r = make_repo()
    r.commit({"a.txt": "".join(LINES)})
    assert edits(r) == {"a.txt": (40,)}
    r.commit({"a.txt": changed(_2="x\n", _3="y\n", _30="z\n")})
    assert edits(r) == {"a.txt": (2, 1)}


@pytest.mark.parametrize("gap", [5, 6, 7])
def test_edits_match_the_hunks_of_a_normal_diff(make_repo, gap):
    r = make_repo()
    r.commit({"a.txt": "".join(LINES)})
    r.commit({"a.txt": changed(_10="x\n", **{f"_{11 + gap}": "y\n"})})
    hunks = r.git("show", "--format=").count("@@ -")
    assert len(edits(r)["a.txt"]) == hunks == (1 if gap <= 6 else 2)


def test_gap_is_measured_around_pure_insertions(make_repo):
    r = make_repo()
    r.commit({"a.txt": "".join(LINES)})
    lines = list(LINES)
    lines[10] += "new\n"
    lines[17] += "new\n"  # seven unchanged lines between the two insertions
    r.commit({"a.txt": "".join(lines)})
    assert len(edits(r)["a.txt"]) == r.git("show", "--format=").count("@@ -") == 2


def test_content_that_looks_like_a_diff_is_not_parsed(make_repo):
    r = make_repo()
    r.commit({"a.txt": "@@ -1 +1 @@\ndiff --git a/x b/x\n\x1eabc\n", "b.txt": "b\n"})
    assert edits(r) == {"a.txt": (3,), "b.txt": (1,)}


def test_files_line_up_across_renames_binaries_and_symlinks(make_repo):
    r = make_repo()
    r.commit({"old.txt": "".join(LINES), "link": "a\nb\n", "z.txt": "z\n"})
    (r.path / "link").unlink()
    (r.path / "link").symlink_to("z.txt")
    r.git("mv", "old.txt", "new.txt")
    r.commit({"logo.png": b"\x00\x01", "z.txt": "zz\n"})
    result = edits(r)
    assert result["new.txt"] == result["logo.png"] == ()
    assert len(result["link"]) == 2
    assert result["z.txt"] == (1,)


def test_user_git_settings_do_not_change_the_result(make_repo, monkeypatch):
    r = make_repo()
    r.commit({"a.txt": "".join(LINES)})
    r.commit({"a.txt": changed(_2="x\n", _30="z\n")})
    settings = {"color.ui": "always", "diff.noprefix": "true", "diff.external": "false",
                "diff.interHunkContext": "50", "diff.context": "9"}  # fmt: skip
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
    for n, (key, value) in enumerate(settings.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{n}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{n}", value)
    assert edits(r) == {"a.txt": (1, 1)}


def test_edits_count_a_replaced_line_once():
    lines = [b"\x1eabc\n", b"diff --git a/a b/a\n", b"@@ -5,2 +5,3 @@ def f():\n", b"-x\n"]
    hunks = parse_hunks(lines)
    assert hunks == {"abc": [[(5, 2, 3)]]}
    assert edits_of(hunks["abc"][0]) == (3,)


def test_read_hunks_reports_git_failures(make_repo):
    r = make_repo()
    r.commit({"a.txt": "a\n"})
    with pytest.raises(GitError, match="nonsense"):
        read_hunks(r.path, "nonsense")


def test_sync_measures_commits_stored_by_an_older_version(make_repo, db_conn, tmp_path):
    r = make_repo()
    r.commit({"a.txt": "a\n", "b.txt": "b\n"})
    repo_id = db.register_repo(db_conn, str(r.path), str(tmp_path / "clone.git"))
    sync_repo(db_conn, repo_id)
    with db_conn:
        db_conn.execute("UPDATE commit_files SET edits = NULL")
    r.commit({"a.txt": "aa\n"})

    result = sync_repo(db_conn, repo_id)

    assert (result.new_commits, result.total_commits, result.full_resync) == (1, 2, False)
    stored = [row["edits"] for row in db_conn.execute("SELECT edits FROM commit_files")]
    assert stored == ["[1]"] * 3
    assert not db.has_unmeasured_files(db_conn, repo_id)


def test_init_schema_upgrades_an_older_database():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE commit_files (id INTEGER PRIMARY KEY, commit_id INTEGER)")
    db.init_schema(conn)
    db.init_schema(conn)
    assert "edits" in {row["name"] for row in conn.execute("PRAGMA table_info(commit_files)")}
