"""Background syncs, at most one at a time per repository."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from eng_insights import db
from eng_insights.git import redact
from eng_insights.ingestion.sync import sync_repo

log = logging.getLogger("eng_insights.web.sync")

SyncState = Literal["idle", "running", "error", "done"]


@dataclass(frozen=True)
class SyncStatus:
    state: SyncState = "idle"
    error: str | None = None
    started_at: str | None = None
    finished_at: str | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat()


class SyncRegistry:
    """In-memory sync status by repository id. Lost on restart by design."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._statuses: dict[int, SyncStatus] = {}

    def get(self, repo_id: int) -> SyncStatus:
        with self._lock:
            return self._statuses.get(repo_id, SyncStatus())

    def try_start(self, repo_id: int) -> bool:
        """Mark the repository as running. False if it already is."""
        with self._lock:
            if self._statuses.get(repo_id, SyncStatus()).state == "running":
                return False
            self._statuses[repo_id] = SyncStatus(state="running", started_at=_now())
            return True

    def finish(self, repo_id: int, error: str | None = None) -> None:
        with self._lock:
            self._statuses[repo_id] = replace(
                self._statuses.get(repo_id, SyncStatus()),
                state="error" if error is not None else "done",
                error=error,
                finished_at=_now(),
            )


def _discover(conn: sqlite3.Connection) -> None:
    """Map commit emails to engineers, if that change has landed."""
    try:
        from eng_insights.identity import discover_engineers
    except ModuleNotFoundError as exc:
        if exc.name != "eng_insights.identity":
            raise
        return
    with conn:
        discover_engineers(conn)


def _run(registry: SyncRegistry, db_path: Path, repo_id: int) -> None:
    token = os.environ.get("GITHUB_TOKEN")
    try:
        conn = db.connect(db_path, wal=True)
        try:
            sync_repo(conn, repo_id, token)
            _discover(conn)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 - shown on the dashboard instead of killing the thread
        message = redact(str(exc), token) or type(exc).__name__
        log.warning("sync of repository %d failed: %s", repo_id, message)
        registry.finish(repo_id, message)
    else:
        registry.finish(repo_id)


def start_sync(registry: SyncRegistry, db_path: Path, repo_id: int) -> threading.Thread | None:
    """Sync in a daemon thread. Returns None if a sync is already running."""
    if not registry.try_start(repo_id):
        return None
    thread = threading.Thread(target=_run, args=(registry, db_path, repo_id), daemon=True)
    thread.start()
    return thread
