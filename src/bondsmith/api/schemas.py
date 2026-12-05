"""Pydantic v2 request schemas for Bondsmith FastAPI v1 endpoints."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bondsmith.domain.models import Bid, CurvePoint, TermSheet


class SinglePriceRequest(BaseModel):
    """Request payload for pricing a single TermSheet."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date
    ytm: float | None = None
    clean_price: float | None = None
    dirty_price: float | None = None
    curve_points: list[CurvePoint] | None = None
    interpolation: str = "monotone_convex"
    spread_bps: float = 0.0
    backend: Literal["scalar", "numpy", "numba"] | None = None
    include_cashflows: bool = True
    include_price_yield_curve: bool = True


class YieldSolveRequest(BaseModel):
    """Request payload for solving YTM & risk from clean or dirty market price."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date
    clean_price: float | None = None
    dirty_price: float | None = None
    backend: Literal["scalar", "numpy", "numba"] | None = None


class RiskRequest(BaseModel):
    """Request payload for computing duration, convexity, DV01, and yield elasticity."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date
    ytm: float
    backend: Literal["scalar", "numpy", "numba"] | None = None


class CashFlowsRequest(BaseModel):
    """Request payload for generating a bond's full cash-flow schedule."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date | None = None
    ytm: float | None = None


class CurveBootstrapRequest(BaseModel):
    """Request payload for bootstrapping a zero/DF curve and optional NSS fit."""

    model_config = ConfigDict(extra="forbid")

    points: list[CurvePoint] | None = None
    simulate: bool = False
    as_of_date: date | None = None
    interpolation: str = "monotone_convex"
    day_count: str = "ACT/365F"
    fit_nss: bool = True


class ZSpreadRequest(BaseModel):
    """Request payload for solving Z-spread over a zero curve."""

    model_config = ConfigDict(extra="forbid")

    bond: TermSheet
    settlement_date: date
    clean_price: float | None = None
    dirty_price: float | None = None
    curve_points: list[CurvePoint] | None = None
    simulate_curve: bool = False
    interpolation: str = "monotone_convex"


class ScenarioRequest(BaseModel):
    """Request payload for portfolio curve-shock revaluation & Taylor attribution."""

    model_config = ConfigDict(extra="forbid")

    bonds: list[TermSheet] | None = None
    use_sample: bool = False
    curve_points: list[CurvePoint] | None = None
    shock: str = "+100bp"
    settlement_date: date | None = None
    interpolation: str = "monotone_convex"
    nominals: list[float] | None = None


class DemandRequest(BaseModel):
    """Request payload for primary-issue bid book clearing & demand elasticity."""

    model_config = ConfigDict(extra="forbid")

    bids: list[Bid] | None = None
    simulate: bool = False
    issue_size: float = Field(default=1000.0, gt=0.0)
    mode: Literal["uniform", "discriminatory"] = "uniform"
    bond: TermSheet | None = None
    settlement_date: date | None = None
    arc_window_bps: float = Field(default=10.0, gt=0.0)
