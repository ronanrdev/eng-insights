"""Server-rendered pages."""

from __future__ import annotations

import sqlite3
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from eng_insights import db
from eng_insights.web.deps import get_conn

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def index(request: Request, conn: Annotated[sqlite3.Connection, Depends(get_conn)]) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(
        request, "index.html", {"repos": db.list_repos(conn)}
    )
