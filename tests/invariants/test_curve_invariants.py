"""Invariant tests for par-curve bootstrapping and dated schedule repricing."""

from __future__ import annotations

from pathlib import Path

import pytest

from bondsmith.conventions.day_count import add_months
from bondsmith.curves import bootstrap_curve, price_off_curve
from bondsmith.domain import Curve, CurvePoint, TermSheet
from bondsmith.ingest import ingest_file

SAMPLE_PAR_CSV = Path(__file__).resolve().parents[2] / "data" / "sample" / "curve_par.csv"


@pytest.fixture(scope="module")
def _bootstrapped_curves() -> tuple[list[CurvePoint], dict[tuple[str, str], Curve]]:
    assert SAMPLE_PAR_CSV.is_file()
    pts = ingest_file(SAMPLE_PAR_CSV).curve_points
    cache: dict[tuple[str, str], Curve] = {}
    for interp in ("monotone_convex", "log_linear_df", "linear_zero", "natural_cubic_zero"):
        for dcc in ("30/360_US", "ACT/ACT_ICMA", "ACT/365F"):
            cache[(interp, dcc)] = bootstrap_curve(
                pts, interpolation=interp, frequency=2, day_count=dcc
            )
    return pts, cache


@pytest.mark.parametrize(
    "interp", ["monotone_convex", "log_linear_df", "linear_zero", "natural_cubic_zero"]
)
@pytest.mark.parametrize("tenor_years", [1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 15.0, 20.0, 30.0])
@pytest.mark.parametrize("day_count", ["30/360_US", "ACT/ACT_ICMA", "ACT/365F"])
def test_par_bond_reprices_to_par_across_interpolators_and_tenors(
    _bootstrapped_curves: tuple[list[CurvePoint], dict[tuple[str, str], Curve]],
    interp: str,
    tenor_years: float,
    day_count: str,
) -> None:
    """Every par instrument matching the curve's conventions reprices to 100 within 1e-8."""
    pts, cache = _bootstrapped_curves
    curve = cache[(interp, day_count)]

    pt = next(p for p in pts if abs(p.tenor_years - tenor_years) < 1e-9)
    assert pt.par_yield is not None

    mat = add_months(curve.as_of_date, round(tenor_years * 12))
    par_bond = TermSheet(
        bond_id=f"PAR_{interp}_{int(tenor_years)}Y",
        face_value=100.0,
        issue_date=curve.as_of_date,
        maturity_date=mat,
        coupon_rate=pt.par_yield,
        frequency=2,
        day_count=day_count,
        business_day_convention="Unadjusted",
    )
    priced = price_off_curve(par_bond, curve.as_of_date, curve, spread_bps=0.0)
    assert abs(priced.clean_price - 100.0) < 1e-8
    assert abs(priced.dirty_price - 100.0) < 1e-8
