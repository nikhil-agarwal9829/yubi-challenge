"""Off-curve pricing and Z-spread root solver."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

from bondsmith.curves.bootstrap import _brent_root, bootstrap_curve
from bondsmith.curves.interpolation import evaluate_discount_factor
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ConvergenceError, ValidationError
from bondsmith.domain.models import CashFlow, Curve, PricingResult, TermSheet
from bondsmith.pricing.risk import compute_risk_from_times
from bondsmith.pricing.scalar import extract_remaining_cashflows_and_times
from bondsmith.pricing.ytm import solve_ytm_from_times


def _extract_curve_arrays(curve: Curve) -> tuple[list[float], list[float], list[float]]:
    """Extract (tenors, continuous_zeros, discount_factors) from a Curve, bootstrapping if par."""
    if any(p.discount_factor is None or p.zero_rate is None for p in curve.points):
        boot = bootstrap_curve(
            curve.points,
            interpolation=curve.interpolation,
            day_count=curve.day_count,
            curve_id=curve.curve_id,
            as_of_date=curve.as_of_date,
        )
        pts = boot.points
    else:
        pts = curve.points

    tenors = [p.tenor_years for p in pts]
    zeros = [float(p.zero_rate) for p in pts if p.zero_rate is not None]
    dfs = [float(p.discount_factor) for p in pts if p.discount_factor is not None]
    return tenors, zeros, dfs


def _dirty_from_curve_times(
    times: Sequence[float],
    amounts: Sequence[float],
    tenors: Sequence[float],
    zeros: Sequence[float],
    dfs: Sequence[float],
    interpolation: str,
    spread_dec: float = 0.0,
) -> float:
    pv = 0.0
    for tk, amt in zip(times, amounts, strict=True):
        df_k = evaluate_discount_factor(tk, tenors, zeros, dfs, interpolation)
        pv += amt * df_k * math.exp(-spread_dec * tk)
    return pv


def price_off_curve(
    bond: TermSheet,
    settlement_date: date,
    curve: Curve,
    *,
    spread_bps: float = 0.0,
    schedule: list[CashFlow] | None = None,
) -> PricingResult:
    """Price a bond off a zero/discount curve with optional continuous Z-spread (in bps).

    Discount factor with continuous Z-spread s = spread_bps / 10000:
      DF_spread(t_k) = DF_curve(t_k) * exp(-s * t_k)
    """
    tenors, zeros, dfs = _extract_curve_arrays(curve)
    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        from bondsmith.conventions import DAY_COUNT_REGISTRY

        dcc = DAY_COUNT_REGISTRY.get(bond.day_count)
        t_end = dcc.year_fraction(settlement_date, bond.maturity_date)
        df = evaluate_discount_factor(t_end, tenors, zeros, dfs, curve.interpolation)
        dirty = bond.face_value * df * math.exp(-(spread_bps / 10000.0) * t_end)
        implied_ytm = ((bond.face_value - dirty) / dirty) / t_end if t_end > 0.0 else 0.0
        return PricingResult(
            bond_id=bond.bond_id,
            settlement_date=settlement_date,
            clean_price=dirty,
            dirty_price=dirty,
            accrued_interest=0.0,
            ytm=implied_ytm,
            macaulay_duration=t_end,
            modified_duration=t_end / (1.0 + implied_ytm * t_end) if t_end > 0.0 else 0.0,
            convexity=0.0,
            dv01=dirty * t_end / 10000.0,
            yield_elasticity=-implied_ytm * t_end,
            z_spread_bps=spread_bps,
            quote_source="curve",
            backend_used="scalar",
            passthrough=dict(bond.passthrough),
        )

    times, amounts, accrued = extract_remaining_cashflows_and_times(
        bond, settlement_date, schedule=schedule
    )
    if not times:
        raise ValidationError(
            f"Bond {bond.bond_id} has no remaining cash flows after {settlement_date}"
        )

    spread_dec = spread_bps / 10000.0
    dirty = _dirty_from_curve_times(
        times, amounts, tenors, zeros, dfs, curve.interpolation, spread_dec
    )
    clean = dirty - accrued
    ytm_res = solve_ytm_from_times(times, amounts, dirty, bond.frequency, bond_id=bond.bond_id)
    risk = compute_risk_from_times(times, amounts, ytm_res.ytm, bond.frequency, dirty=dirty)
    return PricingResult(
        bond_id=bond.bond_id,
        settlement_date=settlement_date,
        clean_price=clean,
        dirty_price=dirty,
        accrued_interest=accrued,
        ytm=ytm_res.ytm,
        macaulay_duration=risk.macaulay_duration,
        modified_duration=risk.modified_duration,
        convexity=risk.convexity,
        dv01=risk.dv01,
        yield_elasticity=risk.yield_elasticity,
        z_spread_bps=spread_bps,
        quote_source="curve",
        backend_used="scalar",
        passthrough=dict(bond.passthrough),
    )


def compute_zspread(
    bond: TermSheet,
    settlement_date: date,
    curve: Curve,
    *,
    clean_price: float | None = None,
    dirty_price: float | None = None,
    tol: float = 1e-12,
    schedule: list[CashFlow] | None = None,
) -> float:
    """Solve continuous zero-volatility spread (in bps) over `curve` matching market price."""
    if clean_price is None and dirty_price is None:
        raise ValidationError("compute_zspread requires clean_price or dirty_price")
    if clean_price is not None and dirty_price is not None:
        raise ValidationError("Specify only one of clean_price or dirty_price")

    times, amounts, accrued = extract_remaining_cashflows_and_times(
        bond, settlement_date, schedule=schedule
    )
    if not times:
        raise ValidationError(
            f"Bond {bond.bond_id} has no remaining cash flows after {settlement_date}"
        )

    if dirty_price is not None:
        target_dirty = float(dirty_price)
    else:
        assert clean_price is not None
        target_dirty = float(clean_price) + accrued
    if target_dirty <= 0.0:
        raise ConvergenceError(f"Non-positive target dirty price {target_dirty} for Z-spread")

    tenors, zeros, dfs = _extract_curve_arrays(curve)
    dfs_base = [
        evaluate_discount_factor(tk, tenors, zeros, dfs, curve.interpolation) for tk in times
    ]

    def _f(s_dec: float) -> float:
        pv = 0.0
        for tk, amt, df0 in zip(times, amounts, dfs_base, strict=True):
            pv += amt * df0 * math.exp(-s_dec * tk)
        return pv - target_dirty

    # Expand bracket cleanly for extreme spreads
    lo, hi = -0.25, 0.50
    while _f(lo) < 0.0 and lo > -2.0:
        lo *= 2.0
    while _f(hi) > 0.0 and hi < 2.0:
        hi *= 2.0
    if _f(lo) * _f(hi) > 0.0:
        raise ConvergenceError(
            f"Z-spread root not bracketed for {bond.bond_id} at target_dirty={target_dirty}"
        )

    spread_dec = _brent_root(_f, lo, hi, tol=min(tol, 1e-13))
    return float(spread_dec * 10000.0)
