"""FastAPI dependencies."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Query, Request

from eng_insights import db
from eng_insights.web.data import View, resolve_view


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One connection per request. FastAPI may open, use and close it on different threads."""
    conn = db.connect(request.app.state.db_path, wal=True, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


def get_view(
    repo_id: int,
    conn: Annotated[sqlite3.Connection, Depends(get_conn)],
    range_key: Annotated[str | None, Query(alias="range")] = None,
    bots: str | None = None,
    sort: str | None = None,
) -> View:
    return resolve_view(conn, repo_id, range_key, bots, sort)
