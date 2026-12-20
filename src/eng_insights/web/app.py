"""Application factory for the local web UI."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException

from eng_insights import db
from eng_insights.web import routes_api, routes_pages, routes_people, routes_teams
from eng_insights.web.data import NotFound
from eng_insights.web.sync import SyncRegistry

HERE = Path(__file__).parent


def _format_date(value: str | date) -> str:
    """`2026-11-03...` becomes `3 Nov 2026`."""
    day = value if isinstance(value, date) else date.fromisoformat(value[:10])
    return f"{day.day} {day:%b %Y}"


def _error_response(request: Request, exc: Exception) -> Response:
    """JSON for the API, a friendly page for everything else."""
    status = exc.status_code if isinstance(exc, HTTPException) else 404
    message = exc.detail if isinstance(exc, HTTPException) else str(exc)
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": message}, status_code=status)
    return request.app.state.templates.TemplateResponse(
        request, "error.html", {"status": status, "message": message}, status_code=status
    )


def create_app(db_path: str | Path, cache_dir: str | Path) -> FastAPI:
    conn = db.connect(db_path, wal=True)
    try:
        db.init_schema(conn)
    finally:
        conn.close()

    # FastAPI's built-in docs pages load scripts from a CDN, so they stay off.
    app = FastAPI(title="eng-insights", docs_url=None, redoc_url=None)
    app.state.db_path = Path(db_path)
    app.state.cache_dir = Path(cache_dir)
    app.state.syncs = SyncRegistry()
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["day"] = _format_date
    templates.env.filters["num"] = lambda value: f"{value:,}".removesuffix(".0")
    templates.env.filters["dec"] = lambda value: "–" if value is None else f"{value:,.1f}"
    app.state.templates = templates
    app.add_exception_handler(NotFound, _error_response)
    app.add_exception_handler(HTTPException, _error_response)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(routes_pages.router)
    app.include_router(routes_api.router)
    app.include_router(routes_teams.router)
    app.include_router(routes_people.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
