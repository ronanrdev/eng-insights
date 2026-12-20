"""Application factory for the local web UI."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from eng_insights import db
from eng_insights.web import routes_pages
from eng_insights.web.sync import SyncRegistry

HERE = Path(__file__).parent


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
    app.state.templates = Jinja2Templates(directory=HERE / "templates")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.include_router(routes_pages.router)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app
