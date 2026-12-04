"""Metamorphic relations verified without an external oracle + 500-bond Decimal cross-check."""

from __future__ import annotations

import os
import random
from datetime import date, timedelta

import pytest

from bondsmith.conventions.day_count import add_months
from bondsmith.curves import bootstrap_curve
from bondsmith.demand import analyze_demand
from bondsmith.domain import Bid, CouponType, CurvePoint, TermSheet
from bondsmith.pricing import decimal_price_from_yield, price_bond

ALL_DAY_COUNTS = (
    "ACT/365F",
    "ACT/360",
    "30/360_US",
    "30/360_US_SIA",
    "30E/360",
    "ACT/ACT_ICMA",
    "ACT/ACT_ISDA",
    "ACT/365L",
)


@pytest.mark.parametrize("dcc", ["30/360_US", "30/360_US_SIA", "30E/360"])
@pytest.mark.parametrize("freq", [1, 2, 4, 12])
def test_whole_coupon_period_shift_invariance(dcc: str, freq: int) -> None:
    """Shifting issue, maturity, and settlement by k whole coupon periods preserves price/risk."""
    step_months = 12 // freq
    issue = date(2024, 3, 15)
    mat = date(2034, 3, 15)
    settle = date(2026, 5, 10)

    b1 = TermSheet(
        bond_id="SHIFT_BASE",
        face_value=100.0,
        issue_date=issue,
        maturity_date=mat,
        coupon_rate=0.0725,
        frequency=freq,
        day_count=dcc,
        business_day_convention="Unadjusted",
    )
    b2 = b1.model_copy(
        update={
            "bond_id": "SHIFT_PLUS1",
            "issue_date": add_months(issue, step_months),
            "maturity_date": add_months(mat, step_months),
        }
    )
    settle2 = add_months(settle, step_months)

    r1 = price_bond(b1, settle, ytm=0.068)
    r2 = price_bond(b2, settle2, ytm=0.068)

    assert r2.clean_price == pytest.approx(r1.clean_price, abs=1e-11)
    assert r2.dirty_price == pytest.approx(r1.dirty_price, abs=1e-11)
    assert r2.accrued_interest == pytest.approx(r1.accrued_interest, abs=1e-11)
    assert r2.modified_duration == pytest.approx(r1.modified_duration, abs=1e-11)
    assert r2.convexity == pytest.approx(r1.convexity, abs=1e-10)
    assert r2.dv01 == pytest.approx(r1.dv01, abs=1e-11)


@pytest.mark.parametrize("dcc", ["ACT/365F", "ACT/360", "ACT/ACT_ISDA", "ACT/ACT_ICMA"])
def test_four_year_leap_cycle_shift_invariance(dcc: str) -> None:
    """Shifting all dates by +4 years (exact Gregorian leap-cycle shift in 2021..2095)."""
    issue = date(2023, 4, 15)
    mat = date(2031, 4, 15)
    settle = date(2025, 6, 1)

    b1 = TermSheet(
        bond_id="LEAP_BASE",
        issue_date=issue,
        maturity_date=mat,
        coupon_rate=0.065,
        frequency=2,
        day_count=dcc,
        business_day_convention="Unadjusted",
    )
    b2 = b1.model_copy(
        update={
            "bond_id": "LEAP_4Y",
            "issue_date": add_months(issue, 48),
            "maturity_date": add_months(mat, 48),
        }
    )
    r1 = price_bond(b1, settle, ytm=0.071)
    r2 = price_bond(b2, add_months(settle, 48), ytm=0.071)
    assert r2.clean_price == pytest.approx(r1.clean_price, abs=1e-11)
    assert r2.accrued_interest == pytest.approx(r1.accrued_interest, abs=1e-11)


def test_batch_permutation_invariance() -> None:
    """Permuting input batches leaves per-bond prices, curves, and auction outputs invariant."""
    rng = random.Random(202612)
    settle = date(2026, 12, 4)

    bonds = [
        TermSheet(
            bond_id=f"PERM_{i:02d}",
            issue_date=date(2023 + (i % 3), 1 + (i % 11), 15),
            maturity_date=date(2028 + i, 1 + (i % 11), 15),
            coupon_rate=0.05 + 0.005 * i,
            frequency=2 if i % 2 == 0 else 1,
            day_count=ALL_DAY_COUNTS[i % len(ALL_DAY_COUNTS)],
            business_day_convention="Unadjusted",
        )
        for i in range(12)
    ]
    perm_bonds = list(bonds)
    rng.shuffle(perm_bonds)

    prices_a = {b.bond_id: price_bond(b, settle, ytm=0.072).clean_price for b in bonds}
    prices_b = {b.bond_id: price_bond(b, settle, ytm=0.072).clean_price for b in perm_bonds}
    assert prices_a == prices_b

    # Curve points permutation
    curve_pts = [
        CurvePoint(as_of_date=settle, tenor_years=t, par_yield=0.065 + 0.001 * idx)
        for idx, t in enumerate((0.5, 1.0, 2.0, 3.0, 5.0, 7.0, 10.0))
    ]
    perm_pts = list(curve_pts)
    rng.shuffle(perm_pts)
    c1 = bootstrap_curve(curve_pts, interpolation="monotone_convex", as_of_date=settle)
    c2 = bootstrap_curve(perm_pts, interpolation="monotone_convex", as_of_date=settle)
    assert [p.zero_rate for p in c1.points] == pytest.approx(
        [p.zero_rate for p in c2.points], abs=1e-13
    )
    assert [p.discount_factor for p in c1.points] == pytest.approx(
        [p.discount_factor for p in c2.points], abs=1e-13
    )

    # Bid book permutation
    bids = [
        Bid(
            issue_id="PERM_ISSUE",
            investor_id=f"INV_{i:02d}",
            bid_yield=0.070 + 0.0002 * i,
            quantity=100.0 + 17.5 * i,
        )
        for i in range(30)
    ]
    perm_bids = list(bids)
    rng.shuffle(perm_bids)
    d1 = analyze_demand(bids, 3000.0, bond=bonds[0], settlement_date=settle)
    d2 = analyze_demand(perm_bids, 3000.0, bond=bonds[0], settlement_date=settle)
    assert d1.clearing_price == pytest.approx(d2.clearing_price or 0.0, abs=1e-12)
    assert d1.arc_elasticity == pytest.approx(d2.arc_elasticity or 0.0, abs=1e-12)
    assert d1.point_elasticity == pytest.approx(d2.point_elasticity or 0.0, abs=1e-12)


def test_float64_vs_decimal_oracle_500_random_bonds() -> None:
    """Float64 fast path agrees with 50-digit Decimal oracle within 1e-9 (100 quick / 500 full)."""
    rng = random.Random(500500)
    n_bonds = 500 if os.getenv("BONDSMITH_TEST_PROFILE", "quick") == "full" else 100
    bdcs = ("Unadjusted", "Following", "ModifiedFollowing", "Preceding")
    cals = ("WeekendsOnly", "IN_NSE", "US_SIFMA")
    freqs = (1, 2, 4, 12)

    for idx in range(n_bonds):
        dcc = ALL_DAY_COUNTS[idx % len(ALL_DAY_COUNTS)]
        freq = freqs[idx % len(freqs)]
        bdc = bdcs[idx % len(bdcs)]
        cal = cals[(idx // 4) % len(cals)]

        issue = date(2022, 1, 1) + timedelta(days=rng.randint(0, 720))
        years = rng.randint(1, 20)
        mat = add_months(issue, years * 12)
        span_days = (mat - issue).days
        settle = issue + timedelta(days=rng.randint(0, max(1, span_days - 10)))

        # Include ZCBs and ex-dividend bonds in mix
        if idx % 25 == 0:
            bond = TermSheet(
                bond_id=f"DEC_{idx:03d}",
                face_value=rng.choice([100.0, 1000.0]),
                issue_date=issue,
                maturity_date=mat,
                coupon_type=CouponType.ZERO,
                coupon_rate=0.0,
                frequency=0,
                day_count=dcc,
                business_day_convention=bdc,
                calendar=cal,
            )
        else:
            ex_days = 7 if idx % 17 == 0 and dcc != "ACT/ACT_ICMA" else 0
            bond = TermSheet(
                bond_id=f"DEC_{idx:03d}",
                face_value=rng.choice([100.0, 1000.0]),
                issue_date=issue,
                maturity_date=mat,
                coupon_type=CouponType.FIXED,
                coupon_rate=round(rng.uniform(0.0, 0.14), 5),
                frequency=freq,
                day_count=dcc,
                business_day_convention=bdc,
                calendar=cal,
                end_of_month=(idx % 7 == 0),
                ex_coupon_days=ex_days,
            )

        ytm = round(rng.uniform(-0.005, 0.16), 6)
        res = price_bond(bond, settle, ytm=ytm)
        dec_clean, dec_dirty, dec_acc = decimal_price_from_yield(bond, settle, ytm)

        scale_tol = 1e-9 * (bond.face_value / 100.0)
        assert abs(res.clean_price - float(dec_clean)) < scale_tol, f"Failed {idx} ({dcc})"
        assert abs(res.dirty_price - float(dec_dirty)) < scale_tol, f"Failed {idx} ({dcc})"
        assert abs(res.accrued_interest - float(dec_acc)) < scale_tol, f"Failed {idx} ({dcc})"
