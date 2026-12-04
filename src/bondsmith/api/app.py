"""FastAPI application factory with health/version endpoints and static UI mount."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from bondsmith.version import APP_NAME, __version__

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app() -> FastAPI:
    """Build and configure the Bondsmith FastAPI application."""
    application = FastAPI(
        title="Bondsmith API",
        version=__version__,
        description="Deterministic, high-throughput bond pricing engine.",
    )

    @application.get("/api/v1/health", tags=["system"])
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok", "service": APP_NAME, "version": __version__})

    @application.get("/api/v1/version", tags=["system"])
    def version() -> JSONResponse:
        return JSONResponse({"service": APP_NAME, "version": __version__})

    if WEB_DIR.is_dir():
        application.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

    return application


app = create_app()
