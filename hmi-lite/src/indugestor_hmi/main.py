"""Aplicación FastAPI de HMI Lite. Arranque: ``uvicorn indugestor_hmi.main:create_app --factory``."""

from __future__ import annotations

import ipaddress
import re
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, errors
from .api import router
from .clock import Clock, SystemClock
from .commands_api import router as commands_router
from .config import Settings
from .hmi_api import router as hmi_router
from .metrics import render_prometheus
from .runtime import Runtime
from .security import LoginThrottle
from .store import Store

CORRELATION_RE = re.compile(r"^[A-Za-z0-9\-]{8,64}$")
CONSOLE_CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


@dataclass
class HmiState:
    settings: Settings
    store: Store
    clock: Clock
    runtime: Runtime
    throttle: LoginThrottle


def allowed_client(request: Request, settings: Settings) -> bool:
    host = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in network for network in settings.allowed_networks)


def create_app(
    settings: Settings | None = None, clock: Clock | None = None, autostart: bool = True
) -> FastAPI:
    settings = settings or Settings.from_env()
    clock = clock or SystemClock()
    store = Store(settings.db_path)
    runtime = Runtime(settings, store, clock)
    state = HmiState(settings, store, clock, runtime, LoginThrottle())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if autostart:
            await runtime.start()
        try:
            yield
        finally:
            if runtime.started:
                await runtime.stop()
            store.close()

    app = FastAPI(
        title="InduGestor HMI Lite",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/local/v1/openapi.json",
    )
    app.state.hmi = state
    errors.install(app)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        incoming = request.headers.get("x-correlation-id", "")
        request.state.correlation_id = (
            incoming if CORRELATION_RE.match(incoming) else str(uuid.uuid4())
        )
        if not allowed_client(request, settings):
            # Fuera del propio equipo y de las redes configuradas: respuesta neutral.
            response = errors.respond(
                request, 403, "permission_denied", "No tienes permiso para realizar esta acción."
            )
        else:
            response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers["Content-Security-Policy"] = CONSOLE_CSP
        return response

    @app.get("/health")
    async def health() -> dict:
        """Vida del proceso: responde mientras el servicio esté en pie."""
        return {"service": "indugestor-hmi-lite", "status": "ok", "version": __version__}

    @app.get("/ready")
    async def ready() -> JSONResponse:
        """Preparado: base abierta, configuración cargada y ciclo de lectura en marcha."""
        checks = {
            "database": store.scalar("SELECT 1") == 1,
            "config_loaded": runtime.config_loaded,
            "scheduler_running": runtime.engine.running,
        }
        ok = all(checks.values())
        return JSONResponse(
            {"status": "ready" if ok else "not_ready", "checks": checks},
            status_code=200 if ok else 503,
        )

    @app.get("/metrics")
    async def metrics() -> PlainTextResponse:
        return PlainTextResponse(
            render_prometheus(runtime.diagnostics()),
            media_type="text/plain; version=0.0.4",
        )

    app.include_router(router)
    app.include_router(hmi_router)
    app.include_router(commands_router)
    _mount_console(app, settings.console_dir)
    return app


def _mount_console(app: FastAPI, console_dir: Path | None) -> None:
    """La consola compilada se sirve desde el propio servicio; funciona sin el MES."""
    if not console_dir or not (console_dir / "index.html").is_file():
        return
    assets = console_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")
    index = console_dir / "index.html"
    root = console_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def console(path: str, request: Request):
        if path.startswith("api/"):
            return errors.respond(request, 404, *errors.MESSAGES[404])
        candidate = (console_dir / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)
