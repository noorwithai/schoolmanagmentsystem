"""FastAPI application factory."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1 import (
    admin,
    attendance,
    auth,
    backups,
    communication,
    dashboard,
    documents,
    exams,
    fees,
    finance,
    homework,
    inspection,
    inventory,
    library,
    license,
    payroll,
    portal,
    setup,
    staff,
    students,
    system,
    timetable,
    transport,
)
from app.core import license as lic
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.rate_limit import api_limiter
from app.services import backup as bk
from app.services.bootstrap import prepare_all_campuses, sync_permissions
from app.services.dispatcher import Worker

log = logging.getLogger("sms")


def _configure_logging() -> None:
    s = get_settings()
    logs = s.data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(logs / "server.log", maxBytes=5_000_000, backupCount=5,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger("sms")
    if not root.handlers:
        root.addHandler(handler)
        root.setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _configure_logging()
    with SessionLocal() as db:
        try:
            sync_permissions(db)
            db.commit()
        except Exception:  # tables may not exist before the first migration
            db.rollback()
            log.exception("Permission sync skipped")
        try:
            prepare_all_campuses(db)  # finance defaults, posting of older fee receipts
            db.commit()
        except Exception:
            db.rollback()
            log.exception("Campus preparation skipped")
    worker = backups_due = None
    if get_settings().environment != "test":
        worker = Worker(SessionLocal)  # sends queued SMS / WhatsApp / email where a provider is set up
        worker.start()
        if bk.supported():
            backups_due = bk.Scheduler()  # the daily backup, and copies to a USB drive / share
            backups_due.start()
    yield
    for t in (worker, backups_due):
        if t:
            t.stop()


# Reachable without a usable license: activation itself, and the health check the installer uses.
LICENSE_FREE_PATHS = {"/api/v1/license", "/api/v1/system/health"}
# With an ended license the system is read-only: looking and printing are allowed, and so are signing
# in and out (POSTs that change nothing).
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
READ_ONLY_FREE_PATHS = {"/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout",
                        "/api/v1/auth/change-password", "/api/v1/exams/annual/report-cards"}


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=s.app_name, version=s.app_version, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        ip = request.client.host if request.client else "?"
        if request.url.path.startswith("/api/") and not api_limiter.hit(ip, 600, 60):
            return JSONResponse({"detail": "Too many requests"}, status_code=429)
        path = request.url.path
        if (s.license_required and path.startswith("/api/") and path not in LICENSE_FREE_PATHS
                and not lic.usable()):
            st = lic.current()
            if lic.readable() and (request.method in READ_METHODS or path in READ_ONLY_FREE_PATHS):
                return await _with_headers(request, call_next)
            if lic.readable():
                return JSONResponse({"detail": "The license has ended, so the system is read-only: you can look at "
                                               "and print records, but not add or change anything. Enter a renewal "
                                               "key to continue.", "code": "license_read_only",
                                     "state": st["state"]}, status_code=402)
            msg = ("This copy has not been activated yet." if st["state"] == "missing"
                   else "The license has ended. Enter a renewal key to continue." if st["state"] == "expired"
                   else "The license key is not valid.")
            return JSONResponse({"detail": msg, "code": "license_required", "state": st["state"]}, status_code=402)
        return await _with_headers(request, call_next)

    async def _with_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/docs"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                "font-src 'self' data:; frame-ancestors 'none'")
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "An unexpected error occurred. It has been logged."},
                            status_code=500)

    for r in (system, license, auth, backups, setup, students, attendance, fees, finance, payroll, exams, documents, dashboard,
              admin, staff, timetable, homework, inspection, library, transport, inventory, communication, portal):
        app.include_router(r.router, prefix="/api/v1")
    app.include_router(portal.accounts, prefix="/api/v1")
    app.include_router(documents.public, prefix="/api/v1")
    app.include_router(backups.public, prefix="/api/v1")

    # Serve the built frontend (production / desktop app) from the same origin.
    dist = s.frontend_dir or Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "Not found")  # unknown API paths must not get the app's HTML page
            f = dist / path
            if path and f.is_file() and dist in f.resolve().parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
