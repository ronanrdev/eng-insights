"""FastAPI dependencies."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Request

from eng_insights import db


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    """One connection per request. FastAPI may open, use and close it on different threads."""
    conn = db.connect(request.app.state.db_path, wal=True, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()
