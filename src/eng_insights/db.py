from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from eng_insights.models import CommitRecord

SCHEMA = """
CREATE TABLE IF NOT EXISTS repos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    local_path TEXT NOT NULL,
    last_synced_sha TEXT,
    last_synced_at TEXT
);
CREATE TABLE IF NOT EXISTS commits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    sha TEXT NOT NULL,
    author_name TEXT NOT NULL,
    author_email TEXT NOT NULL,
    authored_at TEXT NOT NULL,
    message TEXT NOT NULL,
    is_merge INTEGER NOT NULL DEFAULT 0,
    UNIQUE (repo_id, sha)
);
CREATE INDEX IF NOT EXISTS idx_commits_repo_authored ON commits (repo_id, authored_at);
CREATE INDEX IF NOT EXISTS idx_commits_author_email ON commits (author_email);
CREATE TABLE IF NOT EXISTS commit_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    commit_id INTEGER NOT NULL REFERENCES commits(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    old_path TEXT,
    added INTEGER,
    deleted INTEGER,
    is_binary INTEGER NOT NULL DEFAULT 0,
    is_rename INTEGER NOT NULL DEFAULT 0,
    is_generated INTEGER NOT NULL DEFAULT 0,
    edits TEXT,
    recent TEXT
);
CREATE INDEX IF NOT EXISTS idx_commit_files_commit ON commit_files (commit_id);
CREATE TABLE IF NOT EXISTS engineers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    is_bot INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS engineer_emails (
    email TEXT PRIMARY KEY,
    engineer_id INTEGER NOT NULL REFERENCES engineers(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_engineer_emails_engineer ON engineer_emails (engineer_id);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS team_members (
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    engineer_id INTEGER NOT NULL REFERENCES engineers(id) ON DELETE CASCADE,
    PRIMARY KEY (team_id, engineer_id)
);
CREATE INDEX IF NOT EXISTS idx_team_members_engineer ON team_members (engineer_id);
"""


def connect(
    db_path: str | Path, wal: bool = False, check_same_thread: bool = True
) -> sqlite3.Connection:
    """Open a database. `wal` lets readers work while another connection writes.

    Pass `check_same_thread=False` only when one caller at a time uses the connection but may
    move between threads, as a web request does.
    """
    if str(db_path) != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if wal:
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(commit_files)")}
    for column in ("edits", "recent"):  # databases from before these were measured
        if column not in columns:
            conn.execute(f"ALTER TABLE commit_files ADD COLUMN {column} TEXT")


def repo_name_from_url(url: str) -> str:
    parts = [p for p in re.split(r"[/:]", url) if p]
    if parts and parts[-1].endswith(".git"):
        parts[-1] = parts[-1][: -len(".git")]
    return "/".join(parts[-2:])


def find_repo_by_url(conn: sqlite3.Connection, url: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM repos WHERE url = ?", (url,)).fetchone()


def register_repo(conn: sqlite3.Connection, url: str, local_path: str) -> int:
    existing = find_repo_by_url(conn, url)
    if existing is not None:
        return existing["id"]
    cur = conn.execute(
        "INSERT INTO repos (url, name, local_path) VALUES (?, ?, ?)",
        (url, repo_name_from_url(url), local_path),
    )
    return int(cur.lastrowid)


def get_repo(conn: sqlite3.Connection, repo_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM repos WHERE id = ?", (repo_id,)).fetchone()


def list_repos(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM repos ORDER BY id").fetchall()


def insert_commit(conn: sqlite3.Connection, repo_id: int, commit: CommitRecord) -> bool:
    cur = conn.execute(
        "INSERT OR IGNORE INTO commits "
        "(repo_id, sha, author_name, author_email, authored_at, message, is_merge) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            repo_id,
            commit.sha,
            commit.author_name,
            commit.author_email,
            commit.authored_at,
            commit.message,
            int(commit.is_merge),
        ),
    )
    if cur.rowcount == 0:
        return False
    _insert_files(conn, int(cur.lastrowid), commit)
    return True


def _insert_files(conn: sqlite3.Connection, commit_id: int, commit: CommitRecord) -> None:
    conn.executemany(
        "INSERT INTO commit_files "
        "(commit_id, path, old_path, added, deleted, is_binary, is_rename, is_generated, edits, "
        "recent) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                commit_id,
                f.path,
                f.old_path,
                f.added,
                f.deleted,
                int(f.is_binary),
                int(f.is_rename),
                int(f.is_generated),
                None if f.edits is None else json.dumps(f.edits),
                None if f.recent is None else json.dumps(f.recent),
            )
            for f in commit.files
        ],
    )


def has_unmeasured_files(conn: sqlite3.Connection, repo_id: int) -> bool:
    """Whether some files were stored before edits and recent lines were measured."""
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM commit_files f JOIN commits c ON c.id = f.commit_id "
        "WHERE c.repo_id = ? AND (f.edits IS NULL OR f.recent IS NULL))",
        (repo_id,),
    ).fetchone()
    return bool(row[0])


def commit_origins(conn: sqlite3.Connection, repo_id: int) -> dict[str, tuple[str, datetime]]:
    """Who wrote each stored commit and when, by sha."""
    rows = conn.execute(
        "SELECT sha, lower(author_email), authored_at FROM commits WHERE repo_id = ?", (repo_id,)
    )
    return {sha: (email, datetime.fromisoformat(at)) for sha, email, at in rows}


def replace_files(conn: sqlite3.Connection, repo_id: int, commit: CommitRecord) -> None:
    """Store a known commit's files again, with everything now measured about them."""
    row = conn.execute(
        "SELECT id FROM commits WHERE repo_id = ? AND sha = ?", (repo_id, commit.sha)
    ).fetchone()
    conn.execute("DELETE FROM commit_files WHERE commit_id = ?", (row["id"],))
    _insert_files(conn, row["id"], commit)


def count_commits(conn: sqlite3.Connection, repo_id: int) -> int:
    row = conn.execute("SELECT COUNT(*) FROM commits WHERE repo_id = ?", (repo_id,)).fetchone()
    return int(row[0])


def delete_repo_commits(conn: sqlite3.Connection, repo_id: int) -> None:
    conn.execute("DELETE FROM commits WHERE repo_id = ?", (repo_id,))
    conn.execute(
        "UPDATE repos SET last_synced_sha = NULL, last_synced_at = NULL WHERE id = ?", (repo_id,)
    )


def mark_synced(
    conn: sqlite3.Connection, repo_id: int, sha: str | None, at: str | None = None
) -> None:
    when = at or datetime.now(UTC).isoformat()
    conn.execute(
        "UPDATE repos SET last_synced_sha = ?, last_synced_at = ? WHERE id = ?",
        (sha, when, repo_id),
    )
