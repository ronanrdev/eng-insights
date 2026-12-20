"""The admin screen for teams, and the team view."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from statistics import median
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from eng_insights import teams
from eng_insights.identity import list_engineers
from eng_insights.reports import queries
from eng_insights.reports.team import (
    MAX_COMMIT_IMPACT,
    METRICS,
    MIN_REWORK_LINES,
    MemberStats,
    Metric,
    member_stats,
)
from eng_insights.reports.types import ActivityFilter
from eng_insights.web.data import NotFound
from eng_insights.web.deps import get_conn
from eng_insights.web.routes_pages import linker, render, same_origin

router = APIRouter()
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
SPANS = {"28": "28 days", "90": "90 days", "365": "1 year"}
DEFAULT_SPAN = "90"


def get_team(conn: Conn, team_id: int) -> sqlite3.Row:
    team = teams.get_team(conn, team_id) if team_id < 2**63 else None
    if team is None:
        raise NotFound("team not found")
    return team


Team = Annotated[sqlite3.Row, Depends(get_team)]


# Admin


def _teams_page(request: Request, conn: Conn, error: str | None = None, name: str = ""):
    context = {"teams": teams.list_teams(conn), "error": error, "name": name}
    return render(request, "admin_teams.html", context, 400 if error else 200)


def _team_form(
    request: Request, conn: Conn, team: sqlite3.Row, name: str, chosen: set[int], error: str | None
) -> HTMLResponse:
    # Bots are left out unless already chosen. Members come first, then the most active.
    people = [e for e in list_engineers(conn) if not e["is_bot"] or e["id"] in chosen]
    people.sort(key=lambda e: e["id"] not in chosen)
    context = {"team": team, "name": name, "people": people, "chosen": chosen, "error": error}
    return render(request, "admin_team.html", context, 400 if error else 200)


@router.get("/admin/teams", response_class=HTMLResponse)
def admin_teams(request: Request, conn: Conn) -> HTMLResponse:
    return _teams_page(request, conn)


@router.post("/admin/teams", dependencies=[Depends(same_origin)])
def create_team(request: Request, conn: Conn, name: Annotated[str, Form()] = ""):
    try:
        with conn:
            team_id = teams.create_team(conn, name)
    except ValueError as exc:
        return _teams_page(request, conn, str(exc), name)
    return RedirectResponse(f"/admin/teams/{team_id}", status_code=303)


@router.get("/admin/teams/{team_id:int}", response_class=HTMLResponse)
def admin_team(request: Request, conn: Conn, team: Team) -> HTMLResponse:
    chosen = {m["id"] for m in teams.team_members(conn, team["id"])}
    return _team_form(request, conn, team, team["name"], chosen, None)


@router.post("/admin/teams/{team_id:int}", dependencies=[Depends(same_origin)])
def save_team(
    request: Request,
    conn: Conn,
    team: Team,
    name: Annotated[str, Form()] = "",
    member: Annotated[list[int] | None, Form()] = None,
):
    chosen = {m for m in member or [] if 0 < m < 2**63}
    try:
        with conn:
            teams.update_team(conn, team["id"], name, chosen)
    except ValueError as exc:
        return _team_form(request, conn, team, name, chosen, str(exc))
    return RedirectResponse(f"/teams/{team['id']}", status_code=303)


@router.post("/admin/teams/{team_id:int}/delete", dependencies=[Depends(same_origin)])
def delete_team(conn: Conn, team: Team) -> RedirectResponse:
    with conn:
        teams.delete_team(conn, team["id"])
    return RedirectResponse("/admin/teams", status_code=303)


# Team view


@dataclass(frozen=True)
class TeamView:
    span: str
    x: Metric
    y: Metric
    since: date | None
    until: date | None  # exclusive
    members: list[MemberStats]
    unmeasured: bool
    scale: str  # "spread" makes skewed measures logarithmic; "even" does not

    @property
    def last_day(self) -> date | None:
        return self.until - timedelta(days=1) if self.until else None

    @property
    def plotted(self) -> list[MemberStats]:
        return [
            m
            for m in self.members
            if m.commits
            and getattr(m, self.x.key) is not None
            and getattr(m, self.y.key) is not None
        ]

    @property
    def left_off(self) -> list[MemberStats]:
        """People who committed, but not enough to judge one of the measures."""
        return [m for m in self.members if m.commits and m not in self.plotted]


def get_team_view(
    conn: Conn,
    team: Team,
    days: str | None = None,
    x: str | None = None,
    y: str | None = None,
    scale: str | None = None,
) -> TeamView:
    """Unusable values fall back to defaults. The period ends at the latest commit by anyone."""
    span = days if days in SPANS else DEFAULT_SPAN
    x_metric = METRICS.get(x or "", METRICS["impact"])
    y_metric = METRICS.get(y or "", METRICS["rework"])
    if x_metric is y_metric:
        y_metric = METRICS["impact" if x_metric.key == "rework" else "rework"]
    scale = "even" if scale == "even" else "spread"
    last = queries.repo_overview(conn, ActivityFilter()).last_commit
    if last is None:
        return TeamView(span, x_metric, y_metric, None, None, [], False, scale)
    until = date.fromisoformat(last[:10]) + timedelta(days=1)
    since = until - timedelta(days=int(span))
    stats, unmeasured = member_stats(conn, teams.team_members(conn, team["id"]), since, until)
    return TeamView(span, x_metric, y_metric, since, until, stats, unmeasured, scale)


View = Annotated[TeamView, Depends(get_team_view)]


@router.get("/teams", response_class=HTMLResponse)
def first_team(request: Request, conn: Conn):
    found = teams.list_teams(conn)
    if found:
        return RedirectResponse(f"/teams/{found[0]['id']}", status_code=307)
    return render(request, "team.html", {"team": None})


@router.get("/teams/{team_id:int}", response_class=HTMLResponse)
def team_page(request: Request, conn: Conn, team: Team, view: View) -> HTMLResponse:
    current = {"days": view.span, "x": view.x.key, "y": view.y.key, "scale": view.scale}
    context = {
        "team": team,
        "teams": teams.list_teams(conn),
        "view": view,
        "metrics": METRICS,
        "spans": SPANS,
        "max_impact": MAX_COMMIT_IMPACT,
        "min_lines": MIN_REWORK_LINES,
        "link": linker(request, current),
    }
    return render(request, "team.html", context)


@router.get("/api/teams/{team_id:int}/scatter")
def scatter(view: View) -> dict:
    def axis(metric: Metric) -> dict:
        values = [getattr(m, metric.key) for m in view.plotted]
        return {
            **asdict(metric),
            "logarithmic": metric.skewed and view.scale == "spread",
            "median": median(values) if len(values) > 1 else None,
        }

    return {
        "since": view.since,
        "until": view.until,
        "x": axis(view.x),
        "y": axis(view.y),
        "members": [
            {
                "engineer_id": m.engineer_id,
                "name": m.name,
                "x": getattr(m, view.x.key),
                "y": getattr(m, view.y.key),
            }
            for m in view.plotted
        ],
    }
