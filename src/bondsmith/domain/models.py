"""Canonical Pydantic v2 domain models for Bondsmith."""

from __future__ import annotations

import math
from datetime import date
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from bondsmith.domain.enums import AuctionMode, CouponType, InstrumentType, QuoteType, RecordKind


def _require_finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("Numeric field must be finite (NaN/inf forbidden)")
    return value


def _require_positive(value: float) -> float:
    _require_finite(value)
    if value <= 0.0:
        raise ValueError("Numeric field must be strictly > 0")
    return value


def _require_non_negative(value: float) -> float:
    _require_finite(value)
    if value < 0.0:
        raise ValueError("Numeric field must be >= 0")
    return value


FiniteFloat = Annotated[float, AfterValidator(_require_finite)]
PositiveFloat = Annotated[float, AfterValidator(_require_positive)]
NonNegativeFloat = Annotated[float, AfterValidator(_require_non_negative)]

ALLOWED_FREQUENCIES = frozenset({0, 1, 2, 4, 12})
COUPON_BEARING_FREQUENCIES = frozenset({1, 2, 4, 12})


class CouponStep(BaseModel):
    """Single step-up coupon schedule entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effective_date: date
    rate: NonNegativeFloat

    @model_validator(mode="after")
    def _check_rate_bounds(self) -> CouponStep:
        if self.rate > 0.5:
            raise ValueError("coupon_rate out of bounds")
        return self


class AmortisationStep(BaseModel):
    """Single principal amortisation schedule entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    date: date
    principal_pct: PositiveFloat

    @model_validator(mode="after")
    def _check_pct(self) -> AmortisationStep:
        if self.principal_pct > 1.0 + 1e-9:
            raise ValueError("principal_pct must be <= 1.0")
        return self


class OptionStep(BaseModel):
    """Call or put option exercise schedule entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    date: date
    price: PositiveFloat


class TermSheet(BaseModel):
    """Canonical validated bond term sheet."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bond_id: str = Field(min_length=1)
    isin: str | None = None
    name: str | None = None
    issuer: str | None = None
    sector: str | None = None
    rating: str | None = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    market: str | None = None
    instrument_type: InstrumentType = InstrumentType.FIXED_RATE
    preset: str | None = None

    face_value: PositiveFloat = 100.0
    issue_price: PositiveFloat | None = None
    issue_date: date
    dated_date: date | None = None
    first_coupon_date: date | None = None
    penultimate_coupon_date: date | None = None
    maturity_date: date

    coupon_type: CouponType = CouponType.FIXED
    coupon_rate: NonNegativeFloat | None = None
    coupon_steps: list[CouponStep] | None = None
    frequency: int = 2
    day_count: str = "ACT/365F"
    business_day_convention: str = "ModifiedFollowing"
    calendar: str = "WeekendsOnly"
    end_of_month: bool = False
    settlement_days: int = Field(default=1, ge=0)
    ex_coupon_days: int = Field(default=0, ge=0)
    record_date_days: int | None = Field(default=None, ge=0)
    redemption_value: PositiveFloat | None = None

    amortisation_schedule: list[AmortisationStep] | None = None
    call_schedule: list[OptionStep] | None = None
    put_schedule: list[OptionStep] | None = None
    passthrough: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_cross_fields(self) -> TermSheet:
        bond_id_clean = self.bond_id.strip()
        if not bond_id_clean:
            raise ValueError("bond_id must not be blank")
        object.__setattr__(self, "bond_id", bond_id_clean)
        object.__setattr__(self, "currency", self.currency.strip().upper())

        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be strictly after issue_date")

        eff_dated = self.dated_date if self.dated_date is not None else self.issue_date
        if eff_dated < self.issue_date or eff_dated >= self.maturity_date:
            raise ValueError("dated_date must satisfy issue_date <= dated_date < maturity_date")
        object.__setattr__(self, "dated_date", eff_dated)

        if self.redemption_value is None:
            object.__setattr__(self, "redemption_value", self.face_value)

        if self.first_coupon_date is not None and (
            self.first_coupon_date <= eff_dated or self.first_coupon_date > self.maturity_date
        ):
            raise ValueError(
                "first_coupon_date must satisfy dated_date < first_coupon_date <= maturity_date"
            )

        if self.penultimate_coupon_date is not None:
            if (
                self.penultimate_coupon_date <= eff_dated
                or self.penultimate_coupon_date >= self.maturity_date
            ):
                raise ValueError(
                    "penultimate_coupon_date must satisfy "
                    "dated_date < penultimate_coupon_date < maturity_date"
                )
            if (
                self.first_coupon_date is not None
                and self.penultimate_coupon_date < self.first_coupon_date
            ):
                raise ValueError("penultimate_coupon_date must be >= first_coupon_date")

        if self.frequency not in ALLOWED_FREQUENCIES:
            raise ValueError(f"frequency must be in {sorted(ALLOWED_FREQUENCIES)}")

        if self.coupon_type in (CouponType.ZERO, CouponType.TBILL_DISCOUNT):
            if self.coupon_rate is None:
                object.__setattr__(self, "coupon_rate", 0.0)
            elif self.coupon_rate != 0.0:
                raise ValueError("coupon_rate must be 0.0 for zero/tbill_discount bonds")
            if self.frequency != 0:
                raise ValueError("frequency must be 0 for zero/tbill_discount bonds")
        else:
            if self.coupon_rate is None:
                raise ValueError("missing coupon_rate")
            if self.coupon_rate > 0.5:
                raise ValueError("coupon_rate out of bounds")
            if self.frequency not in COUPON_BEARING_FREQUENCIES:
                raise ValueError("frequency must be in {1, 2, 4, 12} for coupon-bearing bonds")

        if self.coupon_type == CouponType.STEP_UP:
            if not self.coupon_steps:
                raise ValueError("coupon_steps required when coupon_type is step_up")
            prev_dt: date | None = None
            for step in self.coupon_steps:
                if step.effective_date < eff_dated or step.effective_date >= self.maturity_date:
                    raise ValueError("coupon_steps dates must lie in [dated_date, maturity_date)")
                if prev_dt is not None and step.effective_date <= prev_dt:
                    raise ValueError(
                        "coupon_steps effective_date values must be strictly ascending"
                    )
                prev_dt = step.effective_date

        if self.amortisation_schedule is not None:
            if not self.amortisation_schedule:
                raise ValueError("amortisation_schedule cannot be empty if provided")
            prev_amort: date | None = None
            total_pct = 0.0
            for a_step in self.amortisation_schedule:
                if a_step.date <= eff_dated or a_step.date > self.maturity_date:
                    raise ValueError(
                        "amortisation_schedule dates must lie in (dated_date, maturity]"
                    )
                if prev_amort is not None and a_step.date <= prev_amort:
                    raise ValueError("amortisation_schedule dates must be strictly ascending")
                prev_amort = a_step.date
                total_pct += a_step.principal_pct
            if abs(total_pct - 1.0) > 1e-6:
                raise ValueError("amortisation_schedule principal_pct must sum to 1.0")

        for opt_name, sched in (
            ("call_schedule", self.call_schedule),
            ("put_schedule", self.put_schedule),
        ):
            if sched is not None:
                prev_opt: date | None = None
                for opt in sched:
                    if opt.date <= self.issue_date or opt.date > self.maturity_date:
                        raise ValueError(
                            f"{opt_name} dates must lie in (issue_date, maturity_date]"
                        )
                    if prev_opt is not None and opt.date <= prev_opt:
                        raise ValueError(f"{opt_name} dates must be strictly ascending")
                    prev_opt = opt.date

        return self


class Quote(BaseModel):
    """Canonical market quote record for a bond."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bond_id: str = Field(min_length=1)
    trade_date: date | None = None
    settlement_date: date | None = None
    quote_type: QuoteType | None = None
    clean_price: PositiveFloat | None = None
    dirty_price: PositiveFloat | None = None
    yield_rate: FiniteFloat | None = None
    spread_bps: FiniteFloat | None = None
    bid: FiniteFloat | None = None
    ask: FiniteFloat | None = None
    is_stale: bool = False
    passthrough: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_quote(self) -> Quote:
        if (
            self.clean_price is None
            and self.dirty_price is None
            and self.yield_rate is None
            and self.spread_bps is None
        ):
            raise ValueError(
                "Quote requires at least one of clean_price, dirty_price, yield_rate, or spread_bps"
            )

        inferred = self.quote_type
        if inferred is None:
            if self.clean_price is not None:
                inferred = QuoteType.CLEAN_PRICE
            elif self.dirty_price is not None:
                inferred = QuoteType.DIRTY_PRICE
            elif self.yield_rate is not None:
                inferred = QuoteType.YIELD
            else:
                inferred = QuoteType.SPREAD
            object.__setattr__(self, "quote_type", inferred)

        if (
            self.bid is not None
            and self.ask is not None
            and inferred
            in (
                QuoteType.CLEAN_PRICE,
                QuoteType.DIRTY_PRICE,
            )
        ):
            if self.bid <= 0.0 or self.ask <= 0.0:
                raise ValueError("Price bid/ask must be > 0")
            if self.ask < self.bid:
                raise ValueError("ask price must be >= bid price")

        return self


class CurvePoint(BaseModel):
    """Single point on a par, zero, or discount curve."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    curve_id: str = Field(default="DEFAULT", min_length=1)
    as_of_date: date
    tenor: str | None = None
    tenor_years: PositiveFloat
    par_yield: FiniteFloat | None = None
    zero_rate: FiniteFloat | None = None
    discount_factor: PositiveFloat | None = None
    passthrough: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_point(self) -> CurvePoint:
        if self.par_yield is None and self.zero_rate is None and self.discount_factor is None:
            raise ValueError(
                "CurvePoint requires at least one of par_yield, zero_rate, or discount_factor"
            )
        if self.par_yield is not None and self.par_yield <= -0.5:
            raise ValueError("par_yield must be > -0.5")
        if self.zero_rate is not None and self.zero_rate <= -0.5:
            raise ValueError("zero_rate must be > -0.5")
        return self


class Curve(BaseModel):
    """Validated term structure of interest rates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    curve_id: str = Field(default="DEFAULT", min_length=1)
    as_of_date: date
    interpolation: str = "monotone_convex"
    day_count: str = "ACT/365F"
    points: list[CurvePoint] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_curve(self) -> Curve:
        tenors = [p.tenor_years for p in self.points]
        if len(tenors) != len(set(tenors)):
            raise ValueError("Curve points must have unique tenor_years")
        if tenors != sorted(tenors):
            object.__setattr__(self, "points", sorted(self.points, key=lambda p: p.tenor_years))
        return self


class Bid(BaseModel):
    """Investor bid in a primary issuance demand book."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    issue_id: str = Field(default="ISSUE_1", min_length=1)
    investor_id: str = Field(min_length=1)
    bid_price: PositiveFloat | None = None
    bid_yield: FiniteFloat | None = None
    quantity: PositiveFloat
    passthrough: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_bid(self) -> Bid:
        if self.bid_price is None and self.bid_yield is None:
            raise ValueError("Bid requires at least one of bid_price or bid_yield")
        if self.bid_yield is not None and self.bid_yield <= -1.0:
            raise ValueError("bid_yield must be > -1.0")
        return self


class CashFlow(BaseModel):
    """Single cash-flow period emitted by the schedule engine."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    period_index: int = Field(ge=1)
    accrual_start: date
    accrual_end: date
    payment_date: date
    reference_start: date
    reference_end: date
    dcf: NonNegativeFloat
    coupon_rate: NonNegativeFloat
    coupon_amount: FiniteFloat
    principal_amount: NonNegativeFloat
    total_amount: FiniteFloat
    is_ex_dividend: bool = False
    is_stub: bool = False


class PricingResult(BaseModel):
    """Canonical single-bond pricing & risk output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bond_id: str
    settlement_date: date
    clean_price: FiniteFloat
    dirty_price: FiniteFloat
    accrued_interest: FiniteFloat
    ytm: FiniteFloat
    macaulay_duration: FiniteFloat
    modified_duration: FiniteFloat
    convexity: FiniteFloat
    dv01: FiniteFloat
    yield_elasticity: FiniteFloat
    z_spread_bps: FiniteFloat | None = None
    quote_source: str = "model"
    backend_used: str = "scalar"
    warnings: list[str] = Field(default_factory=list)
    passthrough: dict[str, Any] = Field(default_factory=dict)


class QuarantinedRow(BaseModel):
    """Invalid input row quarantined with explicit diagnostic reasons."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    row_number: int = Field(ge=1)
    raw_data: dict[str, Any]
    reasons: list[str] = Field(min_length=1)
    stage: str


class IngestionReport(BaseModel):
    """Full provenance, normalisation, default-warning, and quarantine report."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_file: str
    file_sha256: str
    format_detected: str
    record_kind: RecordKind
    rows_read: int = Field(ge=0)
    rows_accepted: int = Field(ge=0)
    rows_quarantined: int = Field(ge=0)
    column_mapping: dict[str, str] = Field(default_factory=dict)
    ignored_fields: list[str] = Field(default_factory=list)
    suggested_mappings: dict[str, tuple[str, float]] = Field(default_factory=dict)
    column_units: dict[str, dict[str, Any]] = Field(default_factory=dict)
    conversions: list[dict[str, Any]] = Field(default_factory=list)
    defaults_applied: dict[str, int] = Field(default_factory=dict)
    row_defaults: list[dict[str, Any]] = Field(default_factory=list)
    duplicate_bond_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    quarantined_rows: list[QuarantinedRow] = Field(default_factory=list)


class IngestionBundle(BaseModel):
    """Canonical records + IngestionReport returned by ingest_file()."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    term_sheets: list[TermSheet] = Field(default_factory=list)
    quotes: list[Quote] = Field(default_factory=list)
    curve_points: list[CurvePoint] = Field(default_factory=list)
    bids: list[Bid] = Field(default_factory=list)
    report: IngestionReport


class DemandPoint(BaseModel):
    """Point on an aggregate demand schedule."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    price: PositiveFloat
    yield_rate: FiniteFloat | None = None
    cumulative_quantity: NonNegativeFloat


class AllocationRow(BaseModel):
    """Investor allocation from primary auction clearing."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    investor_id: str
    bid_quantity: PositiveFloat
    allocated_quantity: NonNegativeFloat
    clearing_price: PositiveFloat
    clearing_yield: FiniteFloat | None = None


class DemandResult(BaseModel):
    """Demand elasticity and primary issue auction clearing output."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    issue_id: str
    issue_size: PositiveFloat
    auction_mode: AuctionMode
    total_bid_quantity: NonNegativeFloat
    bid_to_cover: NonNegativeFloat
    clearing_price: PositiveFloat | None = None
    clearing_yield: FiniteFloat | None = None
    arc_elasticity: FiniteFloat | None = None
    point_elasticity: FiniteFloat | None = None
    arc_window_bps: PositiveFloat | None = None
    arc_price_window: tuple[float, float] | None = None
    arc_elasticity_by_window: dict[str, float | None] = Field(default_factory=dict)
    demand_per_bp: NonNegativeFloat | None = None
    bid_yield_sd_bps: NonNegativeFloat | None = None
    bid_yield_iqr_bps: NonNegativeFloat | None = None
    warnings: list[str] = Field(default_factory=list)
    demand_curve: list[DemandPoint] = Field(default_factory=list)
    allocations: list[AllocationRow] = Field(default_factory=list)


class BondScenarioImpact(BaseModel):
    """Per-bond valuation impact under a curve shock scenario."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bond_id: str
    base_pv: FiniteFloat
    shocked_pv: FiniteFloat
    pnl_full_reval: FiniteFloat
    pnl_dur_conv_approx: FiniteFloat


class ScenarioResult(BaseModel):
    """Portfolio scenario revaluation vs duration+convexity attribution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scenario_name: str
    base_portfolio_pv: FiniteFloat
    shocked_portfolio_pv: FiniteFloat
    pnl_full_reval: FiniteFloat
    pnl_dur_conv_approx: FiniteFloat
    approx_error: FiniteFloat
    bond_impacts: list[BondScenarioImpact] = Field(default_factory=list)
