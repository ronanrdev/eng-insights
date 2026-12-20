"""Seed commits and engineers directly, so report tests do not need identity.py."""

from __future__ import annotations

import hashlib
import sqlite3

from eng_insights import db
from eng_insights.models import CommitRecord, FileChange

# Contract DDL from openspec/changes/add-identity-mapping/design.md.
ENGINEER_TABLES = """
CREATE TABLE IF NOT EXISTS engineers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name TEXT NOT NULL,
    is_bot INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS engineer_emails (
    email TEXT PRIMARY KEY,
    engineer_id INTEGER NOT NULL REFERENCES engineers(id) ON DELETE CASCADE
);
"""


def change(
    path: str = "a.py", added: int | None = 1, deleted: int | None = 0, generated: bool = False
) -> FileChange:
    return FileChange(path, added, deleted, is_binary=added is None, is_generated=generated)


def seed(
    conn: sqlite3.Connection, commits: list[dict], engineers: dict[str, bool]
) -> dict[str, int]:
    """Insert engineers ({name: is_bot}) and commits; return engineer ids by name.

    Each commit is {"by": name} plus optional at, files, message, merge, repo and email.
    The default email is `<name>@example.com`.
    """
    conn.executescript(ENGINEER_TABLES)
    ids = {}
    with conn:
        for name, is_bot in engineers.items():
            cur = conn.execute(
                "INSERT INTO engineers (display_name, is_bot) VALUES (?, ?)", (name, int(is_bot))
            )
            ids[name] = cur.lastrowid
            conn.execute(
                "INSERT INTO engineer_emails VALUES (?, ?)",
                (f"{name.lower()}@example.com", ids[name]),
            )
        for n, spec in enumerate(commits):
            repo = spec.get("repo", "acme/one")
            repo_id = db.register_repo(conn, f"https://github.com/{repo}.git", "unused")
            record = CommitRecord(
                sha=hashlib.sha1(str(n).encode()).hexdigest(),
                parents=("p1", "p2") if spec.get("merge") else ("p1",),
                author_name=spec["by"],
                author_email=spec.get("email", f"{spec['by']}@example.com"),
                authored_at=spec.get("at", "2026-01-05T09:00:00+00:00"),
                message=spec.get("message", "commit"),
                files=tuple(spec.get("files", [change()])),
            )
            db.insert_commit(conn, repo_id, record)
    return ids
