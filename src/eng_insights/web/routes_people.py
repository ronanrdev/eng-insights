"""The admin screen for correcting people: join, separate and rename."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from eng_insights.identity import list_engineers, merge_engineers, rename_engineer, unmerge_email
from eng_insights.web.deps import get_conn
from eng_insights.web.routes_pages import render, same_origin

router = APIRouter(prefix="/admin/people")
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]


def _people_page(request: Request, conn: Conn, error: str | None = None) -> HTMLResponse:
    people = [{**person, "emails": person["emails"].split(", ")} for person in list_engineers(conn)]
    context = {"people": people, "error": error}
    return render(request, "admin_people.html", context, 400 if error else 200)


@router.get("", response_class=HTMLResponse)
def people(request: Request, conn: Conn) -> HTMLResponse:
    return _people_page(request, conn)


@router.get("/merge", response_class=HTMLResponse)
def confirm_merge(
    request: Request, conn: Conn, person: Annotated[list[str] | None, Query()] = None
) -> HTMLResponse:
    """Show who is about to be joined, and ask whose name to keep."""
    chosen = [p for p in list_engineers(conn) if str(p["id"]) in (person or [])]
    if len(chosen) < 2:
        return _people_page(request, conn, "Choose at least two people to join.")
    return render(request, "admin_merge.html", {"people": chosen})


@router.post("/merge", dependencies=[Depends(same_origin)])
def merge(
    request: Request,
    conn: Conn,
    keep: Annotated[int, Form()],
    person: Annotated[list[int], Form()],
):
    try:
        with conn:
            for other in sorted(set(person) - {keep}):
                merge_engineers(conn, keep, other)
    except (ValueError, OverflowError):
        return _people_page(request, conn, "Someone you chose no longer exists. Nothing changed.")
    return RedirectResponse(f"/admin/people#person-{keep}", status_code=303)


@router.post("/split", dependencies=[Depends(same_origin)])
def split(request: Request, conn: Conn, email: Annotated[str, Form()] = ""):
    try:
        with conn:
            person = unmerge_email(conn, email)
    except ValueError:
        return _people_page(request, conn, "That email is already on its own. Nothing changed.")
    return RedirectResponse(f"/admin/people#person-{person}", status_code=303)


@router.post("/rename", dependencies=[Depends(same_origin)])
def rename(
    request: Request,
    conn: Conn,
    person: Annotated[int, Form()],
    name: Annotated[str, Form()] = "",
):
    try:
        with conn:
            rename_engineer(conn, person, " ".join(name.split()))
    except (ValueError, OverflowError):
        return _people_page(request, conn, "Give an existing person a name. Nothing changed.")
    return RedirectResponse(f"/admin/people#person-{person}", status_code=303)
