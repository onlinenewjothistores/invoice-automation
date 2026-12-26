"""FastAPI application: JSON API under /api, and (production) the built React app from frontend/dist."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

import config

from backend.api import admin, auth, bulk, data_management, data_retention, db, invoices, ocr_settings, settings

FRONTEND_DIST = config.BASE_DIR / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_dirs()
    config.setup_logging()
    db.init()
    ocr_settings.apply_saved()                                # OCR stays OFF unless an admin turned it on
    try:
        bulk.recover_after_restart()                          # interrupted bulk batches pause; nothing starts by itself
        bulk.ensure_worker()
    except Exception:
        logging.getLogger("invoice_poc.api").exception("Bulk queue recovery failed")
    try:
        from src.excel_generator import ensure_master
        ensure_master()
    except Exception:
        logging.getLogger("invoice_poc.api").exception("DayBook master could not be prepared")
    # Data Management scheduler: does nothing unless an Admin enabled AND confirmed automatic deletion.
    scheduler = None
    if os.environ.get("APP_RETENTION_SCHEDULER", "1") != "0":
        scheduler = data_retention.Scheduler()
        scheduler.start()
    yield
    if scheduler:
        scheduler.stop()


def create_app() -> FastAPI:
    app = FastAPI(title=config.APP_NAME, version=config.APP_VERSION, lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    if settings.DEV_ORIGINS:                                  # development only (separate Vite server)
        app.add_middleware(CORSMiddleware, allow_origins=settings.DEV_ORIGINS, allow_credentials=True,
                           allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def security_headers(request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path.startswith("/api/"):
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    @app.exception_handler(HTTPException)
    async def http_error(_, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
        return JSONResponse({"error": detail}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, exc: RequestValidationError):
        msg = "; ".join(f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in exc.errors())
        return JSONResponse({"error": {"kind": "Invalid request", "message": msg}}, status_code=422)

    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": config.APP_VERSION}

    for r in (auth.router, invoices.router, admin.router, data_management.router, ocr_settings.router, bulk.router):
        app.include_router(r)

    if FRONTEND_DIST.is_dir():                                # production: serve the built React app
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404, "Not found.")
            f = (FRONTEND_DIST / path).resolve()
            if path and f.is_file() and FRONTEND_DIST.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(FRONTEND_DIST / "index.html")
    return app


app = create_app()
