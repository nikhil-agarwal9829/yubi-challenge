"""Edge-case tests for bond schedules, day counts, stubs, extreme yields, and dates."""

from __future__ import annotations

from datetime import date

import pytest

from bondsmith.conventions import DAY_COUNT_REGISTRY
from bondsmith.domain import ConvergenceError, CouponType, TermSheet
from bondsmith.pricing import (
    compute_accrued_interest,
    decimal_price_from_yield,
    price_bond,
    solve_ytm,
)
from bondsmith.schedule import generate_coupon_periods, generate_schedule


def test_leap_year_and_eom_schedule() -> None:
    """Feb 29 issue/maturity and EOM rule preserve month-ends across leap and non-leap years."""
    bond = TermSheet(
        bond_id="LEAP_EOM",
        issue_date=date(2024, 2, 29),
        maturity_date=date(2029, 2, 28),
        coupon_rate=0.06,
        frequency=2,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Unadjusted",
        end_of_month=True,
    )
    cfs = generate_schedule(bond)
    # 5 years semi-annual = 10 coupon periods; August coupons must snap to Aug 31
    assert len(cfs) == 10
    assert cfs[0].accrual_end == date(2024, 8, 31)
    assert cfs[1].accrual_end == date(2025, 2, 28)
    assert cfs[7].accrual_end == date(2028, 2, 29)  # leap year 2028!
    assert cfs[9].accrual_end == date(2029, 2, 28)


def test_short_and_long_stubs_and_forward_generation() -> None:
    """Dated date, first_coupon_date, penultimate_coupon_date, and forward stubs work cleanly."""
    # Short front stub: dated 2024-04-01, first coupon 2024-07-15, semi-annual to 2026-07-15
    short_front = TermSheet(
        bond_id="STUB_SF",
        issue_date=date(2024, 4, 1),
        first_coupon_date=date(2024, 7, 15),
        maturity_date=date(2026, 7, 15),
        coupon_rate=0.08,
        frequency=2,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Unadjusted",
    )
    cfs_sf = generate_schedule(short_front)
    assert cfs_sf[0].is_stub is True
    assert cfs_sf[0].reference_start == date(2024, 1, 15)
    assert cfs_sf[0].reference_end == date(2024, 7, 15)
    assert all(not c.is_stub for c in cfs_sf[1:])

    # Long front stub: dated 2024-01-01, first coupon 2024-10-15 (9.5 months, semi-annual)
    long_front = TermSheet(
        bond_id="STUB_LF",
        issue_date=date(2024, 1, 1),
        first_coupon_date=date(2024, 10, 15),
        maturity_date=date(2026, 10, 15),
        coupon_rate=0.08,
        frequency=2,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Unadjusted",
    )
    cfs_lf = generate_schedule(long_front)
    assert cfs_lf[0].is_stub is True
    # Long stub DCF > 0.5
    assert cfs_lf[0].dcf > 0.5

    # Forward schedule generation with back stub
    fwd_periods = generate_coupon_periods(
        date(2024, 1, 15), date(2025, 10, 1), frequency=2, direction="forward"
    )
    assert fwd_periods[-1].is_stub is True
    assert fwd_periods[-1].accrual_start == date(2025, 7, 15)


def test_thirty_360_day31_rules() -> None:
    """Verify 30/360 US vs 30E/360 handling on 31st-of-month edge dates."""
    us = DAY_COUNT_REGISTRY.get("30/360_US")
    eu = DAY_COUNT_REGISTRY.get("30E/360")
    # D1 = 30, D2 = 31 -> US clamps D2=30 (diff 0); E clamps D2=30 (diff 0)
    assert us.day_count(date(2024, 1, 30), date(2024, 1, 31)) == 0
    assert eu.day_count(date(2024, 1, 30), date(2024, 1, 31)) == 0
    # D1 = 29, D2 = 31 -> US keeps D2=31 (diff 2); E clamps D2=30 (diff 1)
    assert us.day_count(date(2024, 1, 29), date(2024, 1, 31)) == 2
    assert eu.day_count(date(2024, 1, 29), date(2024, 1, 31)) == 1


def test_settlement_boundaries_and_extreme_yields() -> None:
    """Test settle==issue, settle==coupon, settle==maturity-1d, zero coupon, neg/deep yields."""
    bond = TermSheet(
        bond_id="EDGE_B",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2029, 1, 15),
        coupon_rate=0.06,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    # Settlement on issue date and coupon date -> accrued == 0
    assert compute_accrued_interest(bond, date(2024, 1, 15)) == 0.0
    assert compute_accrued_interest(bond, date(2026, 7, 15)) == 0.0

    # Settlement 1 day before maturity
    res_t_minus_1 = price_bond(bond, date(2029, 1, 14), ytm=0.07)
    assert res_t_minus_1.dirty_price > 100.0
    assert solve_ytm(
        bond, date(2029, 1, 14), dirty_price=res_t_minus_1.dirty_price
    ).ytm == pytest.approx(0.07, abs=1e-10)

    # Zero coupon bond
    zcb = TermSheet(
        bond_id="ZCB",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2034, 1, 15),
        coupon_type=CouponType.ZERO,
        frequency=0,
        day_count="ACT/365F",
        business_day_convention="Unadjusted",
    )
    res_zcb = price_bond(zcb, date(2026, 12, 4), ytm=0.07)
    assert res_zcb.accrued_interest == 0.0
    assert res_zcb.clean_price == res_zcb.dirty_price

    # Negative yield
    res_neg = price_bond(bond, date(2026, 12, 4), ytm=-0.015)
    assert res_neg.clean_price > 100.0
    assert solve_ytm(bond, date(2026, 12, 4), clean_price=res_neg.clean_price).ytm == pytest.approx(
        -0.015, abs=1e-10
    )

    # Deep discount (very low price -> high YTM convergence)
    res_deep = solve_ytm(bond, date(2026, 12, 4), clean_price=25.0)
    assert res_deep.ytm > 0.50
    assert price_bond(bond, date(2026, 12, 4), ytm=res_deep.ytm).clean_price == pytest.approx(
        25.0, abs=1e-10
    )

    # Impossible price (negative / above sum of undiscounted below bracket) raises ConvergenceError
    with pytest.raises(ConvergenceError):
        solve_ytm(bond, date(2026, 12, 4), dirty_price=-5.0)


def test_holiday_rolled_coupon_settlement_accrued() -> None:
    """When coupon falls on Sunday and BDC rolls payment Monday, settling Sunday accrues full."""
    # Regression from QuantLib parity QL-0017: 2025-04-13 is Sunday, Following pays 2025-04-14
    bond_f = TermSheet(
        bond_id="HOL_F",
        issue_date=date(2022, 1, 13),
        maturity_date=date(2026, 1, 13),
        coupon_rate=0.08,
        frequency=4,
        day_count="30/360_US_SIA",
        business_day_convention="Following",
        calendar="WeekendsOnly",
    )
    assert compute_accrued_interest(bond_f, date(2025, 4, 13)) == pytest.approx(2.0, abs=1e-12)
    assert compute_accrued_interest(bond_f, date(2025, 4, 14)) == pytest.approx(
        0.08 * 100.0 / 360.0, abs=1e-12
    )

    # Preceding pays 2025-04-11 -> settling on 2025-04-13 already received coupon -> accrued == 0
    bond_p = bond_f.model_copy(update={"business_day_convention": "Preceding"})
    assert compute_accrued_interest(bond_p, date(2025, 4, 13)) == 0.0


def test_thirty_360_day31_settlement_period_additivity() -> None:
    """Settling on the 31st under 30/360 preserves accrued + remaining == full period."""
    # Regression from QuantLib parity QL-0044: settle 2047-12-31 in [2047-12-15, 2048-03-15]
    bond = TermSheet(
        bond_id="DAY31_ADD",
        issue_date=date(2022, 6, 15),
        maturity_date=date(2050, 6, 15),
        coupon_rate=0.1166,
        frequency=4,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    res = price_bond(bond, date(2047, 12, 31), ytm=0.0829)
    assert res.dirty_price == pytest.approx(107.932089446889, abs=1e-10)


def test_holiday_shifted_discounting_and_decimal_parity() -> None:
    """Discounting preserves additivity when payment_date rolls across accrual_start or settle."""
    # QL-0094: Feb 28 (Sun) rolls to Feb 29 (Mon) -> prev payment > next accrual_start
    b_mod = TermSheet(
        bond_id="QL0094_REG",
        issue_date=date(2020, 8, 29),
        maturity_date=date(2045, 8, 28),
        coupon_rate=0.121,
        frequency=2,
        day_count="30/360_US_SIA",
        business_day_convention="ModifiedFollowing",
        calendar="WeekendsOnly",
    )
    res_mod = price_bond(b_mod, date(2025, 8, 5), ytm=0.1299)
    dec_clean_m, dec_dirty_m, _ = decimal_price_from_yield(b_mod, date(2025, 8, 5), 0.1299)
    assert res_mod.clean_price == pytest.approx(93.54173521516846, abs=1e-10)
    assert abs(res_mod.dirty_price - float(dec_dirty_m)) < 1e-12
    assert abs(res_mod.clean_price - float(dec_clean_m)) < 1e-12

    # QL-0381: settle 2026-11-15 strictly between accrual_end (11-14) and payment_date (11-16)
    b_fol = TermSheet(
        bond_id="QL0381_REG",
        issue_date=date(2021, 11, 14),
        maturity_date=date(2048, 11, 14),
        coupon_rate=0.1299,
        frequency=4,
        day_count="30/360_US_SIA",
        business_day_convention="Following",
        calendar="WeekendsOnly",
    )
    res_fol = price_bond(b_fol, date(2026, 11, 15), ytm=0.0987)
    _, dec_dirty_f, _ = decimal_price_from_yield(b_fol, date(2026, 11, 15), 0.0987)
    assert res_fol.clean_price == pytest.approx(127.92465068060142, abs=1e-10)
    assert abs(res_fol.dirty_price - float(dec_dirty_f)) < 1e-12

    # QL-0807: Preceding shifts payment to 31st before next 1st-of-month accrual_start
    b_pre = TermSheet(
        bond_id="QL0807_REG",
        issue_date=date(2016, 10, 1),
        maturity_date=date(2040, 10, 1),
        coupon_rate=0.1179,
        frequency=12,
        day_count="30/360_US",
        business_day_convention="Preceding",
        calendar="WeekendsOnly",
    )
    res_pre = price_bond(b_pre, date(2033, 10, 10), ytm=0.0827)
    _, dec_dirty_p, _ = decimal_price_from_yield(b_pre, date(2033, 10, 10), 0.0827)
    assert res_pre.clean_price == pytest.approx(118.61303875137274, abs=1e-10)
    assert abs(res_pre.dirty_price - float(dec_dirty_p)) < 1e-12


def test_maturity_on_holiday_settlement_and_feb28_clamped_icma() -> None:
    """Cover settle == maturity_date < payment_date and Feb-clamped ACT/ACT_ICMA regular period."""
    # QL-0113: mat=2042-01-11 (Sat), Following pays 2042-01-13 -> settling on 01-11 accrues full
    b_mat_hol = TermSheet(
        bond_id="MAT_HOL",
        issue_date=date(2022, 11, 12),
        first_coupon_date=date(2023, 1, 11),
        maturity_date=date(2042, 1, 11),
        coupon_rate=0.0362,
        frequency=1,
        day_count="ACT/360",
        business_day_convention="Following",
        calendar="US_SIFMA",
    )
    res_mh = price_bond(b_mat_hol, date(2042, 1, 11), ytm=0.05)
    dec_clean_mh, _, dec_acc_mh = decimal_price_from_yield(b_mat_hol, date(2042, 1, 11), 0.05)
    assert res_mh.accrued_interest == pytest.approx(3.670277777777775, abs=1e-12)
    assert res_mh.clean_price == pytest.approx(99.9719033087766, abs=1e-10)
    assert abs(res_mh.accrued_interest - float(dec_acc_mh)) < 1e-12
    assert abs(res_mh.clean_price - float(dec_clean_mh)) < 1e-12

    # QL-0355: quarterly 2029-05-29 with eom=False steps backward to Feb 28 -> NOT a back stub
    b_icma = TermSheet(
        bond_id="FEB_CLAMP_ICMA",
        issue_date=date(2022, 5, 8),
        maturity_date=date(2029, 5, 29),
        coupon_rate=0.1066,
        frequency=4,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Preceding",
        calendar="IN_NSE",
        end_of_month=False,
    )
    cfs = generate_schedule(b_icma)
    assert not cfs[-1].is_stub
    assert cfs[-1].coupon_amount == pytest.approx(10.66 / 4.0, abs=1e-12)
