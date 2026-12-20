"""JSON endpoints. Response shapes are fixed in openspec/changes/add-web-ui/design.md."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from eng_insights.web import data
from eng_insights.web.deps import get_conn, get_view

router = APIRouter(prefix="/api/repos/{repo_id:int}")
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
RepoView = Annotated[data.View, Depends(get_view)]


def _clamped(text: str | None, default: int, high: int) -> int:
    """Unusable numbers fall back to the default, like every other filter."""
    try:
        return max(1, min(int(text or default), high))
    except ValueError:
        return default


@router.get("/overview")
def overview(request: Request, conn: Conn, view: RepoView) -> dict:
    return data.overview(conn, view, request.app.state.syncs.get(view.repo["id"]).state)


@router.get("/series")
def series(conn: Conn, view: RepoView, top: str | None = None) -> dict:
    return data.series(conn, view, _clamped(top, data.PALETTE_SIZE, data.PALETTE_SIZE))


@router.get("/engineers/{engineer_id:int}/series")
def contributor_series(conn: Conn, view: RepoView, engineer_id: int) -> dict:
    return data.contributor_series(conn, view, engineer_id)


@router.get("/leaderboard")
def leaderboard(conn: Conn, view: RepoView, limit: str | None = None) -> dict:
    rows = data.leaderboard(conn, view)[: _clamped(limit, 50, 1000)]
    return {"sort": view.sort, **view.bounds, "rows": [asdict(row) for row in rows]}


@router.get("/recent")
def recent(conn: Conn, view: RepoView, days: str | None = None) -> dict:
    commits = []
    for commit in data.recent(conn, view, _clamped(days, 14, 3660)):
        fields = asdict(commit)
        fields["engineer"] = fields.pop("engineer_name")
        del fields["repo_name"]
        commits.append(fields)
    return {**view.bounds, "commits": commits}
