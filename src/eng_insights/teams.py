"""Teams and who is in them. Nothing here commits: wrap calls in `with conn:`."""

from __future__ import annotations

import sqlite3
from collections.abc import Collection

MAX_NAME = 80


def list_teams(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """id, name and member count, by name."""
    return conn.execute(
        "SELECT t.id, t.name, COUNT(m.engineer_id) AS members FROM teams t "
        "LEFT JOIN team_members m ON m.team_id = t.id GROUP BY t.id ORDER BY t.name COLLATE NOCASE"
    ).fetchall()


def get_team(conn: sqlite3.Connection, team_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT id, name FROM teams WHERE id = ?", (team_id,)).fetchone()


def team_members(conn: sqlite3.Connection, team_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT e.id, e.display_name FROM team_members m JOIN engineers e ON e.id = m.engineer_id "
        "WHERE m.team_id = ? ORDER BY e.display_name COLLATE NOCASE, e.id",
        (team_id,),
    ).fetchall()


def _valid_name(conn: sqlite3.Connection, name: str, team_id: int | None = None) -> str:
    name = " ".join(name.split())
    if not name:
        raise ValueError("Give the team a name.")
    if len(name) > MAX_NAME:
        raise ValueError(f"Use a name of at most {MAX_NAME} characters.")
    if conn.execute(
        "SELECT 1 FROM teams WHERE name = ? AND id IS NOT ?", (name, team_id)
    ).fetchone():
        raise ValueError(f"There is already a team called {name}.")
    return name


def create_team(conn: sqlite3.Connection, name: str) -> int:
    name = _valid_name(conn, name)
    return int(conn.execute("INSERT INTO teams (name) VALUES (?)", (name,)).lastrowid)


def update_team(
    conn: sqlite3.Connection, team_id: int, name: str, engineer_ids: Collection[int]
) -> None:
    """Rename a team and replace its members. Engineers that no longer exist are skipped."""
    name = _valid_name(conn, name, team_id)
    conn.execute("UPDATE teams SET name = ? WHERE id = ?", (name, team_id))
    conn.execute("DELETE FROM team_members WHERE team_id = ?", (team_id,))
    conn.executemany(
        "INSERT INTO team_members (team_id, engineer_id) SELECT ?, id FROM engineers WHERE id = ?",
        [(team_id, engineer_id) for engineer_id in set(engineer_ids)],
    )


def delete_team(conn: sqlite3.Connection, team_id: int) -> None:
    conn.execute("DELETE FROM teams WHERE id = ?", (team_id,))
