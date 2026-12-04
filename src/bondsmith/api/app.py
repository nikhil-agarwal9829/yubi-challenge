"""FastAPI application factory with health, version, pricing, and static UI mount."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from bondsmith.domain.errors import BondsmithError
from bondsmith.domain.models import TermSheet
from bondsmith.pricing import (
    BACKEND_REGISTRY,
    default_batch_backend_name,
    price_bond,
    resolve_backend,
)
from bondsmith.version import APP_NAME, __version__

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class SinglePriceRequest(BaseModel):
    """API request payload for pricing a single TermSheet with optional backend."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date
    ytm: float | None = None
    clean_price: float | None = None
    dirty_price: float | None = None
    backend: Literal["scalar", "numpy", "numba"] | None = None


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
        resolved_batch = resolve_backend(None, batch=True).name
        return JSONResponse(
            {
                "service": APP_NAME,
                "version": __version__,
                "backends": list(BACKEND_REGISTRY.keys()),
                "default_batch_backend": default_batch_backend_name(),
                "active_batch_backend": resolved_batch,
            }
        )

    @application.post("/api/v1/price", tags=["pricing"])
    def api_price(req: SinglePriceRequest) -> JSONResponse:
        try:
            res = price_bond(
                req.bond,
                req.settlement_date,
                ytm=req.ytm,
                clean_price=req.clean_price,
                dirty_price=req.dirty_price,
                backend=req.backend,
            )
        except BondsmithError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return JSONResponse(res.model_dump(mode="json"))

    if WEB_DIR.is_dir():
        application.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

    return application


app = create_app()
