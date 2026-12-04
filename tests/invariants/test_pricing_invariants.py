"""Property-based financial invariants proved across conventions with Hypothesis."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from bondsmith.domain import CouponType, TermSheet
from bondsmith.pricing import (
    compute_accrued_interest,
    compute_risk,
    decimal_price_from_yield,
    price_bond,
    price_from_yield,
    solve_ytm,
)
from bondsmith.schedule import generate_schedule

_DAY_COUNTS = st.sampled_from(
    ["ACT/365F", "ACT/360", "30/360_US", "30E/360", "ACT/ACT_ICMA", "ACT/ACT_ISDA"]
)
_FREQS = st.sampled_from([1, 2, 4, 12])


@st.composite
def _bonds(draw: st.DrawFn) -> tuple[TermSheet, date, float]:
    issue_offset = draw(st.integers(min_value=0, max_value=700))
    issue = date(2022, 1, 15) + timedelta(days=issue_offset)
    years = draw(st.integers(min_value=2, max_value=25))
    mat = date(issue.year + years, issue.month, min(issue.day, 28))
    freq = draw(_FREQS)
    dcc = draw(_DAY_COUNTS)
    cpn = draw(st.integers(min_value=0, max_value=1500).map(lambda x: x / 10000.0))
    face = draw(st.sampled_from([100.0, 1000.0]))
    bond = TermSheet(
        bond_id="INV",
        face_value=face,
        issue_date=issue,
        maturity_date=mat,
        coupon_rate=cpn,
        frequency=freq,
        day_count=dcc,
        business_day_convention="Unadjusted",
    )
    span_days = (mat - issue).days
    settle_offset = draw(st.integers(min_value=0, max_value=max(1, span_days - 30)))
    settle = issue + timedelta(days=settle_offset)
    ytm = draw(st.integers(min_value=-50, max_value=2000).map(lambda x: x / 10000.0))
    return bond, settle, ytm


@given(data=_bonds())
def test_price_monotonic_convex_and_decimal_oracle(data: tuple[TermSheet, date, float]) -> None:
    """Price is strictly decreasing & convex in yield and matches 50-digit Decimal oracle."""
    bond, settle, y = data
    y1 = y - 0.005
    y2 = y + 0.005
    c1, d1, a1 = price_from_yield(bond, settle, y1)
    c_mid, d_mid, _ = price_from_yield(bond, settle, y)
    c2, d2, _ = price_from_yield(bond, settle, y2)

    assert d1 > d_mid > d2
    assert c1 > c_mid > c2
    assert d_mid < 0.5 * (d1 + d2)

    # Decimal oracle cross-check
    dc_clean, dc_dirty, dc_acc = decimal_price_from_yield(bond, settle, y)
    assert abs(c_mid - float(dc_clean)) < 1e-10
    assert abs(d_mid - float(dc_dirty)) < 1e-10
    assert abs(a1 - float(dc_acc)) < 1e-10


@given(data=_bonds())
def test_ytm_roundtrip_and_linearity(data: tuple[TermSheet, date, float]) -> None:
    """Price(YTM(p)) == p within 1e-10 and pricing scales linearly in face value."""
    bond, settle, y = data
    clean, dirty, _ = price_from_yield(bond, settle, y)
    yres = solve_ytm(bond, settle, dirty_price=dirty)
    assert yres.ytm == pytest.approx(y, abs=1e-10)
    clean_rt, dirty_rt, _ = price_from_yield(bond, settle, yres.ytm)
    assert dirty_rt == pytest.approx(dirty, abs=1e-10)
    assert clean_rt == pytest.approx(clean, abs=1e-10)

    # Linearity: k * face -> k * clean, dirty, accrued
    k = 3.5
    scaled = bond.model_copy(
        update={"face_value": bond.face_value * k, "redemption_value": bond.face_value * k}
    )
    sc_clean, sc_dirty, sc_acc = price_from_yield(scaled, settle, y)
    assert sc_clean == pytest.approx(clean * k, rel=1e-12, abs=1e-12)
    assert sc_dirty == pytest.approx(dirty * k, rel=1e-12, abs=1e-12)
    assert sc_acc == pytest.approx((dirty - clean) * k, rel=1e-12, abs=1e-12)


@given(data=_bonds())
def test_analytic_risk_matches_finite_differences(data: tuple[TermSheet, date, float]) -> None:
    """Analytic DV01/ModDur/Convexity match central 1bp finite differences."""
    bond, settle, y = data
    risk = compute_risk(bond, settle, y)
    h = 1e-4  # 1 bp
    _, d_up, _ = price_from_yield(bond, settle, y + h)
    _, d_mid, _ = price_from_yield(bond, settle, y)
    _, d_dn, _ = price_from_yield(bond, settle, y - h)

    fd_dv01 = (d_dn - d_up) / 2.0
    fd_mod_dur = fd_dv01 / (d_mid * h)
    fd_conv = (d_up - 2.0 * d_mid + d_dn) / (d_mid * h * h)

    assert risk.dv01 == pytest.approx(fd_dv01, rel=1e-5, abs=1e-7)
    assert risk.modified_duration == pytest.approx(fd_mod_dur, rel=1e-5, abs=1e-6)
    assert risk.convexity == pytest.approx(fd_conv, rel=1e-3, abs=1e-4)
    assert risk.yield_elasticity == pytest.approx(-risk.modified_duration * y, abs=1e-12)


@given(data=_bonds())
def test_accrued_bounds_and_cashflow_sum(data: tuple[TermSheet, date, float]) -> None:
    """0 <= accrued <= one coupon, and undiscounted cash flows equal face + sum(coupons)."""
    bond, settle, _ = data
    cfs = generate_schedule(bond, settlement_date=settle)
    assert sum(c.total_amount for c in cfs) == pytest.approx(
        bond.face_value + sum(c.coupon_amount for c in cfs), rel=1e-12, abs=1e-12
    )
    acc = compute_accrued_interest(bond, settle, schedule=cfs)
    max_cpn = max((c.coupon_amount for c in cfs), default=0.0)
    assert -1e-12 <= acc <= max_cpn + 1e-12


def test_par_bond_on_coupon_date_and_zero_coupon_duration() -> None:
    """Coupon==yield on coupon date -> clean==100; ZCB MacDur == TTM."""
    par_bond = TermSheet(
        bond_id="PAR",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2034, 1, 15),
        coupon_rate=0.075,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    res = price_bond(par_bond, date(2026, 7, 15), ytm=0.075)
    assert res.accrued_interest == 0.0
    assert res.clean_price == pytest.approx(100.0, abs=1e-11)

    zcb = TermSheet(
        bond_id="ZCB_DUR",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_type=CouponType.ZERO,
        frequency=0,
        day_count="ACT/365F",
        business_day_convention="Unadjusted",
    )
    settle = date(2026, 12, 4)
    z_res = price_bond(zcb, settle, ytm=0.068)
    expected_ttm = (zcb.maturity_date - settle).days / 365.0
    assert z_res.macaulay_duration == pytest.approx(expected_ttm, abs=1e-12)
