"""Group raw author emails into engineers.

Nothing here commits: wrap calls in `with conn:`.
"""

from __future__ import annotations

import re
import sqlite3
import string
from collections import defaultdict
from dataclasses import dataclass, field

BOT_SUFFIX = "[bot]"
BOT_NAMES = frozenset(
    {"copilot", "dependabot", "renovate", "github-actions", "greenkeeper", "snyk-bot"}
)

_NOREPLY = re.compile(r"(?:\d+\+)?([^@]+)@users\.noreply\.github\.com", re.IGNORECASE)
# SQLite's lower() only changes ASCII, and reports join on it, so match that exactly.
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


@dataclass(frozen=True)
class DiscoveryResult:
    created: int  # engineers created
    name_merged: int  # joins made because emails share an author name


@dataclass
class _Author:
    """What the commits say about one email: {name: (commit count, latest commit)}."""

    email: str
    names: dict[str, tuple[int, str]] = field(default_factory=dict)


def normalise_email(email: str) -> str:
    return email.strip().translate(_ASCII_LOWER)


def noreply_username(email: str) -> str | None:
    """The lowercase GitHub username in a noreply address, or None for any other address."""
    match = _NOREPLY.fullmatch(email.strip())
    return match.group(1).lower() if match else None


def looks_like_bot(name: str, email: str) -> bool:
    local_part = noreply_username(email) or email.strip().rpartition("@")[0]
    candidates = (name.strip().lower(), local_part.lower())
    return any(c.endswith(BOT_SUFFIX) or c in BOT_NAMES for c in candidates)


def _name_key(name: str) -> str | None:
    """A comparable form of a full name. None for single words, which are often usernames."""
    words = name.lower().split()
    return " ".join(words) if len(words) > 1 else None


def _read_authors(conn: sqlite3.Connection, email: str | None = None) -> dict[str, _Author]:
    where, params = ("WHERE lower(author_email) = ?", (email,)) if email is not None else ("", ())
    authors: dict[str, _Author] = {}
    for key, name, count, latest in conn.execute(
        "SELECT lower(author_email), trim(author_name), COUNT(*), MAX(authored_at) "
        f"FROM commits {where} GROUP BY 1, 2 ORDER BY 1, 2",
        params,
    ):
        authors.setdefault(key, _Author(key)).names[name] = (count, latest)
    return authors


def _display_name(authors: list[_Author]) -> str:
    """The name on most commits; the most recent one on a tie; the email if there is none."""
    totals: dict[str, tuple[int, str]] = {}
    for author in authors:
        for name, (count, latest) in author.names.items():
            if name:
                seen, last = totals.get(name, (0, ""))
                totals[name] = (seen + count, max(last, latest))
    return max(totals, key=lambda n: (*totals[n], n)) if totals else authors[0].email


class _Groups:
    """Union-find over emails in which a group never holds two existing engineers."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}
        self.owner: dict[str, int | None] = {}

    def add(self, node: str, owner: int | None = None) -> None:
        self._parent[node] = node
        self.owner[node] = owner

    def find(self, node: str) -> str:
        while self._parent[node] != node:
            self._parent[node] = self._parent[self._parent[node]]
            node = self._parent[node]
        return node

    def join(self, a: str, b: str) -> bool:
        a, b = self.find(a), self.find(b)
        if a == b or (self.owner[a] is not None and self.owner[b] is not None):
            return False
        self._parent[b] = a
        if self.owner[a] is None:
            self.owner[a] = self.owner[b]
        return True


def _insert_engineer(conn: sqlite3.Connection, authors: list[_Author]) -> int:
    name = _display_name(authors)
    is_bot = any(looks_like_bot(name, a.email) for a in authors)
    cur = conn.execute(
        "INSERT INTO engineers (display_name, is_bot) VALUES (?, ?)", (name, int(is_bot))
    )
    return int(cur.lastrowid)


def discover_engineers(conn: sqlite3.Connection) -> DiscoveryResult:
    """Map every unmapped author email to an engineer. Existing mappings never change."""
    if not conn.in_transaction:
        # Take the write lock before reading, so two syncs cannot both claim an email.
        conn.execute("BEGIN IMMEDIATE")
    mapped = {
        row["email"]: (row["engineer_id"], row["display_name"], row["is_bot"])
        for row in conn.execute(
            "SELECT ee.email, ee.engineer_id, e.display_name, e.is_bot FROM engineer_emails ee "
            "JOIN engineers e ON e.id = ee.engineer_id ORDER BY ee.engineer_id, ee.email"
        )
    }
    authors = _read_authors(conn)
    new = {email: author for email, author in authors.items() if email not in mapped}
    if not new:
        return DiscoveryResult(0, 0)

    groups = _Groups()
    for email, (engineer_id, _, _) in mapped.items():
        groups.add(email, engineer_id)
    for email in new:
        groups.add(email)

    def join_by(keys_of) -> int:
        """Join emails that share a key. Mapped emails come first, so they claim keys."""
        first: dict[str, str] = {}
        joined = 0
        for email in (*mapped, *new):
            for key in keys_of(email):
                joined += groups.join(first.setdefault(key, email), email)
        return joined

    def usernames(email: str) -> list[str]:
        username = noreply_username(email)
        return [username] if username else []

    def full_names(email: str) -> list[str]:
        names = list(authors[email].names) if email in authors else []
        if email in mapped:
            _, display_name, is_bot = mapped[email]
            names.append(display_name)
        else:
            is_bot = any(looks_like_bot(name, email) for name in names)
        return [] if is_bot else [key for key in map(_name_key, names) if key]

    join_by(usernames)
    name_merged = join_by(full_names)

    members: dict[str, list[_Author]] = defaultdict(list)
    for email, author in new.items():
        members[groups.find(email)].append(author)
    created = 0
    for root, group in members.items():
        engineer_id = groups.owner[root]
        if engineer_id is None:
            engineer_id = _insert_engineer(conn, group)
            created += 1
        conn.executemany(
            "INSERT INTO engineer_emails (email, engineer_id) VALUES (?, ?)",
            [(author.email, engineer_id) for author in group],
        )
    return DiscoveryResult(created, name_merged)


def _require_engineer(conn: sqlite3.Connection, engineer_id: int) -> None:
    if conn.execute("SELECT 1 FROM engineers WHERE id = ?", (engineer_id,)).fetchone() is None:
        raise ValueError(f"no engineer with id {engineer_id}")


def merge_engineers(conn: sqlite3.Connection, keep_id: int, remove_id: int) -> None:
    """Move every email of `remove_id` to `keep_id`, whose name and bot flag win."""
    if keep_id == remove_id:
        raise ValueError(f"cannot merge engineer {keep_id} into itself")
    _require_engineer(conn, keep_id)
    _require_engineer(conn, remove_id)
    conn.execute(
        "UPDATE engineer_emails SET engineer_id = ? WHERE engineer_id = ?", (keep_id, remove_id)
    )
    conn.execute(
        "INSERT OR IGNORE INTO team_members (team_id, engineer_id) "
        "SELECT team_id, ? FROM team_members WHERE engineer_id = ?",
        (keep_id, remove_id),
    )
    conn.execute("DELETE FROM engineers WHERE id = ?", (remove_id,))


def unmerge_email(conn: sqlite3.Connection, email: str) -> int:
    """Give an email its own new engineer and return the new id."""
    email = normalise_email(email)
    row = conn.execute(
        "SELECT engineer_id, (SELECT COUNT(*) FROM engineer_emails o "
        "WHERE o.engineer_id = ee.engineer_id) AS emails FROM engineer_emails ee WHERE email = ?",
        (email,),
    ).fetchone()
    if row is None:
        raise ValueError(f"unknown email: {email}")
    if row["emails"] == 1:
        raise ValueError(f"{email} is the only email of engineer {row['engineer_id']}")
    author = _read_authors(conn, email).get(email, _Author(email))
    engineer_id = _insert_engineer(conn, [author])
    conn.execute(
        "UPDATE engineer_emails SET engineer_id = ? WHERE email = ?", (engineer_id, email)
    )
    return engineer_id


def rename_engineer(conn: sqlite3.Connection, engineer_id: int, name: str) -> None:
    _require_engineer(conn, engineer_id)
    if not name.strip():
        raise ValueError("the name cannot be empty")
    conn.execute("UPDATE engineers SET display_name = ? WHERE id = ?", (name.strip(), engineer_id))


def set_bot(conn: sqlite3.Connection, engineer_id: int, is_bot: bool) -> None:
    _require_engineer(conn, engineer_id)
    conn.execute("UPDATE engineers SET is_bot = ? WHERE id = ?", (int(is_bot), engineer_id))


def list_engineers(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """id, display_name, is_bot, emails (comma-joined) and commit_count, most commits first."""
    return conn.execute(
        """
        SELECT e.id, e.display_name, e.is_bot,
               COALESCE(GROUP_CONCAT(ee.email, ', '), '') AS emails,
               COALESCE(SUM(n.commits), 0) AS commit_count
        FROM engineers e
        LEFT JOIN engineer_emails ee ON ee.engineer_id = e.id
        LEFT JOIN (SELECT lower(author_email) AS email, COUNT(*) AS commits
                   FROM commits GROUP BY 1) n ON n.email = ee.email
        GROUP BY e.id
        ORDER BY commit_count DESC, e.display_name, e.id
        """
    ).fetchall()
