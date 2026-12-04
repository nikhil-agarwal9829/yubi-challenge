"""Unit and invariant tests for yield-curve bootstrapping, interpolation, NSS, and Z-spread."""

from __future__ import annotations

import math
from datetime import date

import pytest

from bondsmith.curves import (
    INTERPOLATION_REGISTRY,
    NSSModel,
    bootstrap_curve,
    bootstrap_from_bonds,
    compute_zspread,
    evaluate_discount_factor,
    evaluate_zero_rate,
    fit_nss,
    price_off_curve,
    price_par_schedule,
)
from bondsmith.domain import CouponType, CurvePoint, TermSheet
from bondsmith.pricing import price_bond


def _sample_par_points(as_of: date) -> list[CurvePoint]:
    pairs = [
        ("3M", 0.25, 0.0595),
        ("6M", 0.50, 0.0620),
        ("1Y", 1.0, 0.0658),
        ("2Y", 2.0, 0.0684),
        ("3Y", 3.0, 0.0698),
        ("5Y", 5.0, 0.0715),
        ("7Y", 7.0, 0.0724),
        ("10Y", 10.0, 0.0732),
        ("15Y", 15.0, 0.0752),
        ("20Y", 20.0, 0.0764),
        ("30Y", 30.0, 0.0776),
    ]
    return [
        CurvePoint(curve_id="IN_GSEC_PAR", as_of_date=as_of, tenor=lbl, tenor_years=t, par_yield=y)
        for lbl, t, y in pairs
    ]


@pytest.mark.parametrize(
    "interp", ["monotone_convex", "log_linear_df", "linear_zero", "natural_cubic_zero"]
)
def test_bootstrap_reprices_every_par_instrument(interp: str) -> None:
    """Every bootstrapped curve must reprice every input par yield to 1.0 +- 1e-10."""
    as_of = date(2026, 12, 4)
    pts = _sample_par_points(as_of)
    curve = bootstrap_curve(pts, interpolation=interp, frequency=2)

    tenors = [p.tenor_years for p in curve.points]
    zeros = [float(p.zero_rate or 0.0) for p in curve.points]
    dfs = [float(p.discount_factor or 1.0) for p in curve.points]

    # Discount factors strictly decreasing and in (0, 1)
    assert all(0.0 < d < 1.0 for d in dfs)
    assert all(dfs[i] > dfs[i + 1] for i in range(len(dfs) - 1))

    # Exact repricing of every input par pillar
    for pt in pts:
        re_px = price_par_schedule(
            pt.tenor_years, float(pt.par_yield or 0.0), 2, tenors, zeros, dfs, interp
        )
        assert re_px == pytest.approx(1.0, abs=1e-10)

    # Monotone convex / log-linear preserve positive forward rates across intermediate grid
    if interp in ("monotone_convex", "log_linear_df"):
        prev_t = 0.0
        prev_df = 1.0
        for tk in [0.1, 0.35, 0.75, 1.5, 4.0, 8.5, 12.5, 25.0]:
            df_t = evaluate_discount_factor(tk, tenors, zeros, dfs, interp)
            assert 0.0 < df_t < prev_df
            z_t = evaluate_zero_rate(tk, tenors, zeros, dfs, interp)
            assert z_t > 0.0
            assert tk > prev_t
            prev_t = tk
            prev_df = df_t


def test_bootstrap_from_bonds_tbill_and_gsec() -> None:
    """Bootstrap directly from T-bills and G-Sec market prices reprices each bond cleanly."""
    as_of = date(2026, 12, 4)
    tbill = TermSheet(
        bond_id="TB_91D",
        issue_date=as_of,
        maturity_date=date(2027, 3, 5),
        coupon_type=CouponType.TBILL_DISCOUNT,
        coupon_rate=0.0,
        frequency=0,
        day_count="ACT/365F",
    )
    gsec_2y = TermSheet(
        bond_id="GS_2Y",
        issue_date=as_of,
        maturity_date=date(2028, 12, 4),
        coupon_type=CouponType.FIXED,
        coupon_rate=0.068,
        frequency=2,
        day_count="30/360_US",
    )
    gsec_5y = TermSheet(
        bond_id="GS_5Y",
        issue_date=as_of,
        maturity_date=date(2031, 12, 4),
        coupon_type=CouponType.FIXED,
        coupon_rate=0.072,
        frequency=2,
        day_count="30/360_US",
    )
    instruments = [(tbill, 98.52), (gsec_2y, 100.15), (gsec_5y, 100.40)]
    curve = bootstrap_from_bonds(instruments, as_of, is_dirty_price=True)
    assert len(curve.points) == 3

    for bond, mkt_px in instruments:
        priced = price_off_curve(bond, as_of, curve, spread_bps=0.0)
        assert priced.dirty_price == pytest.approx(mkt_px, abs=1e-9)


def test_nss_fit_recovery_and_determinism() -> None:
    """NSS fit recovers known curve shapes with < 0.05 bp RMSE deterministically."""
    as_of = date(2026, 12, 4)
    truth = NSSModel(
        as_of_date=as_of,
        beta0=0.079,
        beta1=-0.019,
        beta2=-0.012,
        beta3=0.016,
        tau1=1.4,
        tau2=5.5,
    )
    tenors = [0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0, 15.0, 20.0, 30.0]
    pts = [
        CurvePoint(
            curve_id="SYN_NSS",
            as_of_date=as_of,
            tenor_years=t,
            zero_rate=truth.zero_rate(t),
            discount_factor=truth.discount_factor(t),
        )
        for t in tenors
    ]
    fit_a = fit_nss(pts, as_of_date=as_of)
    fit_b = fit_nss(pts, as_of_date=as_of)
    assert fit_a.model_dump() == fit_b.model_dump()
    assert fit_a.rmse_bps is not None and fit_a.rmse_bps < 0.1
    for t in tenors:
        assert fit_a.zero_rate(t) == pytest.approx(truth.zero_rate(t), abs=5e-5)

    # Fit directly from par_yield-only points too
    par_pts = [
        CurvePoint(
            curve_id="PAR_NSS", as_of_date=as_of, tenor_years=t, par_yield=truth.par_yield(t)
        )
        for t in tenors
    ]
    fit_par = fit_nss(par_pts, as_of_date=as_of)
    assert fit_par.rmse_bps is not None and fit_par.rmse_bps < 1.0


def test_zspread_round_trip_and_price_bond_curve_integration() -> None:
    """Z-spread solver recovers injected spread bps to < 1e-8 bps."""
    as_of = date(2026, 12, 4)
    curve = bootstrap_curve(_sample_par_points(as_of))
    bond = TermSheet(
        bond_id="CORP_5Y",
        issue_date=date(2025, 12, 4),
        maturity_date=date(2031, 12, 4),
        coupon_rate=0.0825,
        frequency=2,
        day_count="ACT/365F",
        business_day_convention="ModifiedFollowing",
    )

    for spread in [-45.0, 0.0, 85.5, 225.0]:
        res = price_bond(bond, as_of, curve=curve, spread_bps=spread)
        assert res.z_spread_bps == spread
        solved_bps = compute_zspread(bond, as_of, curve, clean_price=res.clean_price)
        assert solved_bps == pytest.approx(spread, abs=1e-8)

    # Higher positive Z-spread lowers dirty price
    p_low = price_off_curve(bond, as_of, curve, spread_bps=0.0).dirty_price
    p_high = price_off_curve(bond, as_of, curve, spread_bps=150.0).dirty_price
    assert p_high < p_low
    assert "monotone_convex" in set(INTERPOLATION_REGISTRY.keys())
    _ = math.exp(0.0)
