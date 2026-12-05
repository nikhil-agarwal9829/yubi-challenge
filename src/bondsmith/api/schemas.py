"""Pydantic v2 request schemas for Bondsmith FastAPI v1 endpoints (strict finite floats)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from bondsmith.domain.models import Bid, CurvePoint, FiniteFloat, PositiveFloat, TermSheet


class SinglePriceRequest(BaseModel):
    """Request payload for pricing a single TermSheet."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bond: TermSheet
    settlement_date: date
    ytm: FiniteFloat | None = None
    clean_price: PositiveFloat | None = None
    dirty_price: PositiveFloat | None = None
    curve_points: list[CurvePoint] | None = None
    interpolation: str = "monotone_convex"
    spread_bps: FiniteFloat = 0.0
    backend: Literal["scalar", "numpy", "numba"] | None = None
    include_cashflows: bool = True
    include_price_yield_curve: bool = True


class YieldSolveRequest(BaseModel):
    """Request payload for solving YTM & risk from clean or dirty market price."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bond: TermSheet
    settlement_date: date
    clean_price: PositiveFloat | None = None
    dirty_price: PositiveFloat | None = None
    backend: Literal["scalar", "numpy", "numba"] | None = None


class RiskRequest(BaseModel):
    """Request payload for computing duration, convexity, DV01, and yield elasticity."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bond: TermSheet
    settlement_date: date
    ytm: FiniteFloat
    backend: Literal["scalar", "numpy", "numba"] | None = None


class CashFlowsRequest(BaseModel):
    """Request payload for generating a bond's full cash-flow schedule."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bond: TermSheet
    settlement_date: date | None = None
    ytm: FiniteFloat | None = None


class CurveBootstrapRequest(BaseModel):
    """Request payload for bootstrapping a zero/DF curve and optional NSS fit."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    points: list[CurvePoint] | None = None
    simulate: bool = False
    as_of_date: date | None = None
    interpolation: str = "monotone_convex"
    day_count: str = "ACT/365F"
    fit_nss: bool = True


class ZSpreadRequest(BaseModel):
    """Request payload for solving Z-spread over a zero curve."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bond: TermSheet
    settlement_date: date
    clean_price: PositiveFloat | None = None
    dirty_price: PositiveFloat | None = None
    curve_points: list[CurvePoint] | None = None
    simulate_curve: bool = False
    interpolation: str = "monotone_convex"


class ScenarioRequest(BaseModel):
    """Request payload for portfolio curve-shock revaluation & Taylor attribution."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bonds: list[TermSheet] | None = None
    use_sample: bool = False
    curve_points: list[CurvePoint] | None = None
    shock: str = "+100bp"
    settlement_date: date | None = None
    interpolation: str = "monotone_convex"
    nominals: list[PositiveFloat] | None = None


class DemandRequest(BaseModel):
    """Request payload for primary-issue bid book clearing & demand elasticity."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    bids: list[Bid] | None = None
    simulate: bool = False
    issue_size: PositiveFloat | None = None
    mode: Literal["uniform", "discriminatory"] = "uniform"
    bond: TermSheet | None = None
    settlement_date: date | None = None
    arc_window_bps: PositiveFloat = 10.0
