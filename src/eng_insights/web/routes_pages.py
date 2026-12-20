"""Server-rendered pages. Filters live in the URL; only the charts need JavaScript."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Annotated
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from eng_insights import db, teams
from eng_insights.ingestion.clone import cache_path_for
from eng_insights.reports.types import ActivityFilter
from eng_insights.web import activity, data
from eng_insights.web.deps import get_conn, get_view
from eng_insights.web.sync import start_sync
from eng_insights.web.validation import normalise_github_url

router = APIRouter()
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
RepoView = Annotated[data.View, Depends(get_view)]
FEED_LIMIT = 50


def same_origin(request: Request) -> None:
    """Stop other websites from submitting forms to this server through the user's browser."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "this form was submitted from another site")


def render(request: Request, template: str, context: dict, status: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request, template, context, status_code=status
    )


def _index(request: Request, conn: sqlite3.Connection, error: str | None = None) -> HTMLResponse:
    context = {"rows": data.index_rows(conn), "error": error}
    return render(request, "index.html", context, 400 if error else 200)


def linker(request: Request, current: dict[str, object]) -> Callable[..., str]:
    """`link(path, **changes)` builds a URL that keeps the current filters."""

    def link(path: str = request.url.path, **changes: object) -> str:
        return f"{path}?{urlencode(current | changes, doseq=True)}"

    return link


def _view_context(request: Request, view: data.View, **filters: object) -> dict:
    """What every filtered page needs, including `link` for URLs that keep the filters."""
    current = {"range": view.range, "bots": int(view.bots), "sort": view.sort} | filters
    link = linker(request, current)
    return {"view": view, "repo": view.repo, "link": link, "feed_limit": FEED_LIMIT}


@router.get("/", response_class=HTMLResponse)
def index(request: Request, conn: Conn) -> HTMLResponse:
    return _index(request, conn)


@router.post("/repos", dependencies=[Depends(same_origin)])
def add_repo(request: Request, conn: Conn, url: Annotated[str, Form()] = ""):
    try:
        url = normalise_github_url(url)
    except ValueError as exc:
        return _index(request, conn, str(exc))
    state = request.app.state
    with conn:
        repo_id = db.register_repo(conn, url, str(cache_path_for(state.cache_dir, url)))
    if db.get_repo(conn, repo_id)["last_synced_at"] is None:
        start_sync(state.syncs, state.db_path, repo_id)
    return RedirectResponse(f"/repos/{repo_id}", status_code=303)


@router.post("/repos/{repo_id:int}/sync", dependencies=[Depends(same_origin)])
def sync_now(request: Request, view: RepoView) -> RedirectResponse:
    repo_id = view.repo["id"]
    start_sync(request.app.state.syncs, request.app.state.db_path, repo_id)
    return RedirectResponse(f"/repos/{repo_id}", status_code=303)


@router.get("/repos/{repo_id:int}", response_class=HTMLResponse)
def dashboard(request: Request, conn: Conn, view: RepoView) -> HTMLResponse:
    sync = request.app.state.syncs.get(view.repo["id"])
    context = _view_context(request, view) | {
        "sync": sync,
        "overview": data.overview(conn, view, sync.state),
        "stored_commits": db.count_commits(conn, view.repo["id"]),
        "rows": data.leaderboard(conn, view),
        "slots": data.color_slots(conn, view),
        "recent": data.recent(conn, view),
    }
    return render(request, "dashboard.html", context)


@router.get("/repos/{repo_id:int}/engineers/{engineer_id:int}", response_class=HTMLResponse)
def contributor(
    request: Request, conn: Conn, view: RepoView, engineer_id: int
) -> HTMLResponse:
    own, name = data.contributor_view(conn, view, engineer_id)
    rows = data.leaderboard(conn, own)
    context = _view_context(request, view) | {
        "engineer_id": engineer_id,
        "name": name,
        "row": rows[0] if rows else None,
        "recent": data.recent(conn, own, days=None),
    }
    return render(request, "contributor.html", context)


def _grid_page(
    request: Request, grid: activity.Grid | None, repos: list[sqlite3.Row], context: dict
) -> HTMLResponse:
    """`repos` are the repositories that the grid may contain."""
    return render(request, "activity.html", {
        "grid": grid,
        "repos": {repo["id"]: repo for repo in repos},
        "spans": activity.SPANS,
        "diameter": activity.diameter,
        "commit_url": activity.commit_url,
    } | context)  # fmt: skip


@router.get("/repos/{repo_id:int}/activity", response_class=HTMLResponse)
def repo_activity(
    request: Request,
    conn: Conn,
    view: RepoView,
    days: str | None = None,
    end: str | None = None,
) -> HTMLResponse:
    grid = activity.build_grid(conn, view.flt, days, end)
    filters = {"days": grid.span, "end": grid.days[-1]} if grid else {}
    context = _view_context(request, view, **filters) | {"bots": view.bots}
    return _grid_page(request, grid, [view.repo], context)


@router.get("/activity", response_class=HTMLResponse)
def all_activity(
    request: Request,
    conn: Conn,
    repo: Annotated[list[str] | None, Query()] = None,
    team: str | None = None,
    days: str | None = None,
    end: str | None = None,
    bots: str | None = None,
) -> HTMLResponse:
    """Everyone in every repository, or one team or some repositories. Unknown ids are ignored."""
    repos = db.list_repos(conn)
    selected = [r["id"] for r in repos if str(r["id"]) in (repo or [])]
    all_teams = teams.list_teams(conn)
    team_id = next((t["id"] for t in all_teams if str(t["id"]) == team), None)
    flt = ActivityFilter(
        repo_ids=tuple(selected) or None,
        engineer_ids=None
        if team_id is None
        else tuple(m["id"] for m in teams.team_members(conn, team_id)),
        include_bots=bots == "1",
    )
    grid = activity.build_grid(conn, flt, days, end)
    current: dict[str, object] = {"repo": selected, "bots": int(flt.include_bots)}
    if team_id is not None:
        current["team"] = team_id
    if grid:
        current |= {"days": grid.span, "end": grid.days[-1]}
    context = {
        "repo": None,
        "selected": selected,
        "teams": all_teams,
        "team_id": team_id,
        "bots": flt.include_bots,
        "link": linker(request, current),
    }
    return _grid_page(request, grid, repos, context)
