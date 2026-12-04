"""Stress curve shifts and extreme boundary bond portfolios."""

from __future__ import annotations

from datetime import date, timedelta

from bondsmith.domain.enums import CouponType, InstrumentType
from bondsmith.domain.models import Curve, CurvePoint, TermSheet
from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE


def apply_curve_shock(
    curve: Curve,
    *,
    name: str,
    deltas_bps_by_point: list[float],
) -> Curve:
    """Create a shocked Curve by shifting each knot zero rate (allowing negative rates)."""
    if len(deltas_bps_by_point) != len(curve.points):
        raise ValueError("deltas_bps_by_point length must match curve.points")
    pts: list[CurvePoint] = []
    for pt, dbps in zip(curve.points, deltas_bps_by_point, strict=True):
        dz = dbps / 10000.0
        z_base = float(pt.zero_rate if pt.zero_rate is not None else 0.0)
        z_new = max(-0.45, z_base + dz)
        par_new = (pt.par_yield + dz) if pt.par_yield is not None else None
        pts.append(
            CurvePoint(
                curve_id=f"{curve.curve_id}_{name}",
                as_of_date=curve.as_of_date,
                tenor=pt.tenor,
                tenor_years=pt.tenor_years,
                par_yield=par_new,
                zero_rate=z_new,
                discount_factor=None,
            )
        )
    return Curve(
        curve_id=f"{curve.curve_id}_{name}",
        as_of_date=curve.as_of_date,
        interpolation=curve.interpolation,
        day_count=curve.day_count,
        points=pts,
    )


def build_stress_curves(base_curve: Curve) -> dict[str, Curve]:
    """Build stress curves: +-100/200/300bp parallel, steepener, flattener, butterfly, neg."""
    tenors = [p.tenor_years for p in base_curve.points]
    t_mid = 5.0
    t_max = max(tenors) if tenors else 30.0
    scenarios: dict[str, list[float]] = {
        "parallel_p100bp": [100.0] * len(tenors),
        "parallel_m100bp": [-100.0] * len(tenors),
        "parallel_p200bp": [200.0] * len(tenors),
        "parallel_m200bp": [-200.0] * len(tenors),
        "parallel_p300bp": [300.0] * len(tenors),
        "parallel_m300bp": [-300.0] * len(tenors),
        "steepener": [(-75.0 + 175.0 * (t / t_max)) for t in tenors],
        "flattener": [(75.0 - 175.0 * (t / t_max)) for t in tenors],
        "butterfly": [
            (-60.0 if (t < 1.0 or t > 15.0) else 80.0 * (1.0 - abs(t - t_mid) / 10.0))
            for t in tenors
        ],
        "negative_rates": [-850.0] * len(tenors),
    }
    return {
        name: apply_curve_shock(base_curve, name=name, deltas_bps_by_point=deltas)
        for name, deltas in scenarios.items()
    }


def build_stress_bonds(as_of_date: date = DEFAULT_VALUATION_DATE) -> list[TermSheet]:
    """Build extreme boundary TermSheets: 0%, 25%, 40y maturity, settle==maturity-1d."""
    return [
        TermSheet(
            bond_id="STRESS_0PCT",
            issue_date=date(2024, 1, 15),
            maturity_date=date(2034, 1, 15),
            coupon_type=CouponType.ZERO,
            instrument_type=InstrumentType.ZERO_COUPON,
            coupon_rate=0.0,
            frequency=0,
            day_count="ACT/365F",
            rating="AAA",
        ),
        TermSheet(
            bond_id="STRESS_25PCT",
            issue_date=date(2024, 6, 15),
            maturity_date=date(2034, 6, 15),
            coupon_type=CouponType.FIXED,
            coupon_rate=0.25,
            frequency=2,
            day_count="30/360_US",
            rating="BBB",
        ),
        TermSheet(
            bond_id="STRESS_40Y",
            issue_date=date(2025, 1, 15),
            maturity_date=date(2065, 1, 15),
            coupon_type=CouponType.FIXED,
            coupon_rate=0.0785,
            frequency=2,
            day_count="30/360_US",
            preset="IN_GSEC",
            rating="SOV",
        ),
        TermSheet(
            bond_id="STRESS_MAT_MINUS_1D",
            issue_date=date(2021, 12, 5),
            maturity_date=as_of_date + timedelta(days=1),
            coupon_type=CouponType.FIXED,
            coupon_rate=0.0710,
            frequency=2,
            day_count="ACT/365F",
            rating="AA",
        ),
    ]
