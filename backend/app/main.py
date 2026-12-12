"""ASGI entry point: ``python -m uvicorn app.main:app --port 8787`` (binds 127.0.0.1 by default).

Serves the API under /api and, if ``app/static`` exists (built frontend), the SPA at /
with index.html fallback for client-side routes.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from .api import api_router
from .api.remote_guard import AccessGuard
from .config import STATIC_DIR, Config
from .container import Container, build_container
from .domain import Conflict, NotFound
from .shared.filenames import is_within


def create_app(container: Container | None = None, *, config: Config | None = None,
               static_dir: Path | None = STATIC_DIR) -> FastAPI:
    """``container`` may be injected (tests); otherwise it is built at startup from MG_* env vars."""
    cfg = container.config if container else (config or Config.from_env())
    logging.basicConfig(level=getattr(logging, cfg.log_level, logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = container or build_container(cfg)
        app.state.container = c
        await c.start()
        try:
            yield
        finally:
            await c.stop()

    app = FastAPI(title="Downloader UI", version="1.0.0", lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    if container is not None:
        app.state.container = container

    @app.exception_handler(NotFound)
    async def _not_found(_: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc) or "Not found"}, status_code=404)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": validation_message(exc.errors())}, status_code=422)

    @app.exception_handler(Conflict)
    async def _conflict(_: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    app.include_router(api_router())
    _mount_spa(app, static_dir)
    def access_code() -> str:
        c = getattr(app.state, "container", None)
        return c.access_codes.get() if c else ""

    app.add_middleware(AccessGuard, allowed_origins=cfg.allowed_origins, allowed_hosts=cfg.allowed_hosts,
                       remote_enabled=lambda: cfg.remote, access_code=access_code)
    return app


def validation_message(errors: list[dict]) -> str:
    """Pydantic error list -> one readable sentence, e.g. "quality: Input should be 'best', ..."."""
    parts = []
    for err in errors:
        loc = [str(x) for x in err.get("loc", ()) if x not in ("body", "query", "path", "form")]
        msg = str(err.get("msg") or "invalid value")
        parts.append(f"{'.'.join(loc)}: {msg}" if loc else msg)
    return "; ".join(parts) or "Invalid request"


def _mount_spa(app: FastAPI, static_dir: Path | None) -> None:
    if static_dir is None or not (static_dir / "index.html").is_file():
        return
    root = static_dir.resolve()
    index = root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(404, "Not found")
        if full_path:
            candidate = (root / full_path)
            if is_within(candidate, root) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
