"""Differential parity tests comparing Bondsmith curve bootstrapping vs QuantLib."""

from __future__ import annotations

import math
from datetime import date

import pytest

ql = pytest.importorskip("QuantLib")

from bondsmith.conventions.day_count import add_months  # noqa: E402
from bondsmith.curves import bootstrap_from_bonds, compute_zspread, price_off_curve  # noqa: E402
from bondsmith.domain import CouponType, TermSheet  # noqa: E402


def _to_ql_date(d: date) -> ql.Date:
    return ql.Date(d.day, d.month, d.year)


@pytest.mark.parametrize(
    ("bs_interp", "ql_cls_name"),
    [
        ("log_linear_df", "PiecewiseLogLinearDiscount"),
        ("linear_zero", "PiecewiseLinearZero"),
    ],
)
def test_bootstrapped_discount_factors_and_curve_pricing_vs_quantlib(
    bs_interp: str, ql_cls_name: str
) -> None:
    """Compare bootstrapped discount factors, bond prices, and Z-spread against QuantLib."""
    as_of = date(2026, 12, 4)
    ql_today = _to_ql_date(as_of)
    ql.Settings.instance().evaluationDate = ql_today

    ql_dc = ql.Actual365Fixed()
    ql_cal = ql.WeekendsOnly()

    # Build matching zero/coupon pillar helpers directly from TermSheets and FixedRateBondHelpers
    pillars = [
        (3, 0.0595, True),
        (6, 0.0620, True),
        (12, 0.0655, False),
        (24, 0.0680, False),
        (60, 0.0715, False),
        (120, 0.0735, False),
    ]

    ql_helpers: list[ql.RateHelper] = []
    bs_instruments: list[tuple[TermSheet, float]] = []

    for idx, (months, par_rate, is_short) in enumerate(pillars):
        mat = add_months(as_of, months)
        ql_mat = _to_ql_date(mat)
        if is_short:
            # Zero-coupon money-market pillar: simple price 100 / (1 + r * DCF)
            dcf_m = (mat - as_of).days / 365.0
            px = 100.0 / (1.0 + par_rate * dcf_m)
            tb = TermSheet(
                bond_id=f"P_{idx}",
                issue_date=as_of,
                maturity_date=mat,
                coupon_type=CouponType.TBILL_DISCOUNT,
                coupon_rate=0.0,
                frequency=0,
                day_count="ACT/365F",
                business_day_convention="Unadjusted",
            )
            bs_instruments.append((tb, px))
            ql_sched = ql.Schedule(
                ql_today,
                ql_mat,
                ql.Period(ql.Once),
                ql.NullCalendar(),
                ql.Unadjusted,
                ql.Unadjusted,
                ql.DateGeneration.Backward,
                False,
            )
            ql_helpers.append(
                ql.FixedRateBondHelper(
                    ql.QuoteHandle(ql.SimpleQuote(px)),
                    0,
                    100.0,
                    ql_sched,
                    [0.0],
                    ql_dc,
                    ql.Unadjusted,
                )
            )
        else:
            b = TermSheet(
                bond_id=f"P_{idx}",
                issue_date=as_of,
                maturity_date=mat,
                coupon_type=CouponType.FIXED,
                coupon_rate=par_rate,
                frequency=2,
                day_count="ACT/365F",
                business_day_convention="Unadjusted",
            )
            bs_instruments.append((b, 100.0))
            ql_sched = ql.Schedule(
                ql_today,
                ql_mat,
                ql.Period(ql.Semiannual),
                ql.NullCalendar(),
                ql.Unadjusted,
                ql.Unadjusted,
                ql.DateGeneration.Backward,
                False,
            )
            ql_helpers.append(
                ql.FixedRateBondHelper(
                    ql.QuoteHandle(ql.SimpleQuote(100.0)),
                    0,
                    100.0,
                    ql_sched,
                    [par_rate],
                    ql_dc,
                    ql.Unadjusted,
                )
            )

    bs_curve = bootstrap_from_bonds(
        bs_instruments, as_of, is_dirty_price=True, interpolation=bs_interp
    )
    ql_factory = getattr(ql, ql_cls_name)
    ql_curve = ql_factory(ql_today, ql_helpers, ql_dc)
    _ = ql_cal

    for pt in bs_curve.points:
        t = pt.tenor_years
        ql_df = float(ql_curve.discount(t))
        assert pt.discount_factor is not None
        assert abs(pt.discount_factor - ql_df) < 1e-10

    # Price an off-the-run 4Y 8% corporate bond off both bootstrapped curves and compare Z-spread
    corp = TermSheet(
        bond_id="OFF_4Y",
        issue_date=as_of,
        maturity_date=add_months(as_of, 48),
        coupon_rate=0.08,
        frequency=2,
        day_count="ACT/365F",
        business_day_convention="Unadjusted",
    )
    bs_priced = price_off_curve(corp, as_of, bs_curve, spread_bps=125.0)
    ql_corp_sched = ql.Schedule(
        ql_today,
        _to_ql_date(add_months(as_of, 48)),
        ql.Period(ql.Semiannual),
        ql.NullCalendar(),
        ql.Unadjusted,
        ql.Unadjusted,
        ql.DateGeneration.Backward,
        False,
    )
    ql_corp = ql.FixedRateBond(0, 100.0, ql_corp_sched, [0.08], ql_dc, ql.Unadjusted)
    spread_quote = ql.SimpleQuote(0.0125)
    ql_spread_curve = ql.ZeroSpreadedTermStructure(
        ql.YieldTermStructureHandle(ql_curve),
        ql.QuoteHandle(spread_quote),
        ql.Continuous,
        ql.Semiannual,
        ql_dc,
    )
    ql_corp.setPricingEngine(ql.DiscountingBondEngine(ql.YieldTermStructureHandle(ql_spread_curve)))
    assert abs(bs_priced.clean_price - float(ql_corp.cleanPrice())) < 1e-8

    # Z-spread back-solver parity
    bs_zs = compute_zspread(corp, as_of, bs_curve, clean_price=float(ql_corp.cleanPrice()))
    ql_zs = (
        float(
            ql.CashFlows.zSpread(
                ql_corp.cashflows(),
                float(ql_corp.cleanPrice()),
                ql_curve,
                ql_dc,
                ql.Continuous,
                ql.Semiannual,
                False,
                ql_today,
                ql_today,
            )
        )
        * 10000.0
    )
    assert abs(bs_zs - ql_zs) < 1e-6
    _ = math.exp(0.0)
