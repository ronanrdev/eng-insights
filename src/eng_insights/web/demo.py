"""A made-up but realistic database, for trying the UI and for tests."""

from __future__ import annotations

import hashlib
import random
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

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
CREATE INDEX IF NOT EXISTS idx_engineer_emails_engineer ON engineer_emails (engineer_id);
"""

PEOPLE = (
    "Ada Moreno", "Ben Okafor", "Chloe Lindqvist", "Dev Raman", "Elif Kaya", "Femi Adeyemi",
    "Grace Holt", "Hiro Tanabe", "Ines Duarte", "Jonas Weber", "Kira Novak", "Liam Byrne",
)  # fmt: skip
BOTS = ("dependabot[bot]", "pre-commit-ci[bot]")
# Repository name -> number of people who commit to it.
REPOS = {"web-app": 12, "payments-api": 7, "infra": 3}
DAYS = 182
LAST_DAY = date(2026, 11, 30)
SUBJECTS = (
    "Fix flaky test", "Add retry to client", "Refactor config loading", "Update docs",
    "Handle empty response", "Improve error message", "Remove dead code", "Speed up query",
)  # fmt: skip


def _email(name: str) -> str:
    return name.lower().replace(" ", ".") + "@example.com"


def _files(rng: random.Random, bot: bool) -> tuple[FileChange, ...]:
    if bot:
        return (FileChange("package-lock.json", rng.randint(5, 300), 5, is_generated=True),
                FileChange("package.json", 1, 1))  # fmt: skip
    files = [
        FileChange(f"src/module_{n}.py", int(rng.lognormvariate(2.5, 1)), rng.randint(0, 25))
        for n in rng.sample(range(30), rng.randint(1, 5))
    ]
    if rng.random() < 0.1:
        files.append(FileChange("uv.lock", rng.randint(100, 900), 80, is_generated=True))
    return tuple(files)


def make_demo_db(path: str | Path) -> None:
    """Create the same three repositories and six months of commits every time."""
    rng = random.Random(7)
    conn = db.connect(path)
    try:
        db.init_schema(conn)
        conn.executescript(ENGINEER_TABLES)
        with conn:
            for name in PEOPLE + BOTS:
                cur = conn.execute(
                    "INSERT INTO engineers (display_name, is_bot) VALUES (?, ?)",
                    (name, int(name in BOTS)),
                )
                conn.execute(
                    "INSERT INTO engineer_emails (email, engineer_id) VALUES (?, ?)",
                    (_email(name), cur.lastrowid),
                )
            for repo, team_size in REPOS.items():
                _add_repo(conn, rng, repo, PEOPLE[:team_size])
    finally:
        conn.close()


def _add_repo(conn, rng: random.Random, repo: str, team: tuple[str, ...]) -> None:
    url = f"https://github.com/eng-insights-demo/{repo}.git"
    repo_id = db.register_repo(conn, url, f".cache/repos/eng-insights-demo__{repo}.git")
    authors = team + BOTS
    # Uneven on purpose: a few regulars, then a long tail.
    weights = [1 / (n + 1.5) for n in range(len(team))] + [0.12, 0.06]
    sha = ""
    count = 0
    for offset in range(DAYS):
        day = LAST_DAY - timedelta(days=DAYS - 1 - offset)
        busy = 1 if day.weekday() >= 5 else 5
        # The last day always has a commit, so the data ends on LAST_DAY.
        commits = max(rng.randint(0, busy), int(day == LAST_DAY))
        for minute in sorted(rng.sample(range(8 * 60, 19 * 60), commits)):
            author = rng.choices(authors, weights)[0]
            if day == LAST_DAY:
                author = team[0]
            merge = bool(sha) and author not in BOTS and day != LAST_DAY and rng.random() < 0.08
            parent, count = sha, count + 1
            sha = hashlib.sha1(f"{repo}-{count}".encode()).hexdigest()
            when = datetime.combine(day, time(minute // 60, minute % 60), UTC)
            record = CommitRecord(
                sha=sha,
                parents=(parent, parent) if merge else (parent,) if parent else (),
                author_name=author,
                author_email=_email(author),
                authored_at=when.isoformat(),
                message="Merge branch" if merge else
                "Bump dependencies" if author in BOTS else rng.choice(SUBJECTS),
                files=() if merge else _files(rng, author in BOTS),
            )  # fmt: skip
            db.insert_commit(conn, repo_id, record)
    db.mark_synced(conn, repo_id, sha, f"{LAST_DAY.isoformat()}T20:00:00+00:00")
