"""Differential parity tests comparing Bondsmith against QuantLib oracle."""

from __future__ import annotations

import calendar as py_calendar
import json
import os
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

ql = pytest.importorskip("QuantLib")

from bondsmith.conventions import BDC_REGISTRY, CALENDAR_REGISTRY  # noqa: E402
from bondsmith.conventions.day_count import add_months  # noqa: E402
from bondsmith.domain import CouponType, TermSheet  # noqa: E402
from bondsmith.pricing import price_bond, solve_ytm  # noqa: E402
from bondsmith.schedule import generate_schedule  # noqa: E402

PARITY_REPORT_PATH = Path(__file__).resolve().parents[2] / "benchmarks" / "parity_report.json"
PARITY_REPORT_QUICK_PATH = (
    Path(__file__).resolve().parents[2] / "benchmarks" / "parity_report_quick.json"
)

_QL_FREQ = {
    1: ql.Annual,
    2: ql.Semiannual,
    4: ql.Quarterly,
    12: ql.Monthly,
}

_QL_BDC = {
    "Unadjusted": ql.Unadjusted,
    "Following": ql.Following,
    "ModifiedFollowing": ql.ModifiedFollowing,
    "Preceding": ql.Preceding,
}


def _to_ql_date(d: date) -> Any:
    return ql.Date(d.day, d.month, d.year)


def _to_ql_calendar(cal_name: str) -> Any:
    if cal_name == "WeekendsOnly":
        return ql.WeekendsOnly()
    cal = CALENDAR_REGISTRY.get(cal_name)
    bcal = ql.BespokeCalendar(cal_name)
    bcal.addWeekend(ql.Saturday)
    bcal.addWeekend(ql.Sunday)
    for hd in cal.holidays:
        bcal.addHoliday(_to_ql_date(hd))
    return bcal


def _to_ql_daycount(dcc_name: str) -> Any:
    if dcc_name == "ACT/365F":
        return ql.Actual365Fixed()
    if dcc_name == "ACT/360":
        return ql.Actual360()
    if dcc_name == "30/360_US":
        return ql.Thirty360(ql.Thirty360.BondBasis)
    if dcc_name == "30/360_US_SIA":
        return ql.Thirty360(ql.Thirty360.USA)
    if dcc_name == "30E/360":
        return ql.Thirty360(ql.Thirty360.EurobondBasis)
    if dcc_name == "ACT/ACT_ICMA":
        return ql.ActualActual(ql.ActualActual.ISMA)
    if dcc_name == "ACT/ACT_ISDA":
        return ql.ActualActual(ql.ActualActual.ISDA)
    raise ValueError(f"Unsupported parity day count: {dcc_name}")


def _make_maturity_with_day(rng: random.Random, issue: date, years: int, idx: int) -> date:
    target_year = issue.year + years
    target_month = issue.month
    last_dom = py_calendar.monthrange(target_year, target_month)[1]
    mode = idx % 6
    if mode == 0:
        # Force explicit Feb 28/29 or month-end (29/30/31)
        if idx % 12 == 0:
            target_month = 2
            # Leap maturity year (divisible by 4) vs non-leap year
            target_year = 2028 + 4 * rng.randint(0, 5) if idx % 24 == 0 else target_year
            day = py_calendar.monthrange(target_year, 2)[1]
        else:
            day = last_dom
    elif mode == 1 and last_dom >= 30:
        day = rng.choice([29, 30, last_dom])
    elif mode == 2:
        day = rng.choice([28, 29] if last_dom >= 29 else [28])
    else:
        day = min(issue.day, last_dom)
    return date(target_year, target_month, day)


def _apply_stub_dates(
    *,
    stub_kind: str,
    issue: date,
    mat: date,
    freq: int,
    eom: bool,
) -> tuple[date, date | None, date | None]:
    """Return (issue_date, first_coupon_date, penultimate_coupon_date) valid for QuantLib."""
    if stub_kind == "none" or freq == 0 or (mat - issue).days < 750:
        return issue, None, None

    step = 12 // freq
    anchor_eom = eom and mat.day == py_calendar.monthrange(mat.year, mat.month)[1]
    if stub_kind in ("front_short", "front_long"):
        # Compute first grid date strictly after issue by stepping back from mat
        cur = mat
        while True:
            nxt = add_months(cur, -step, end_of_month=anchor_eom)
            if nxt <= issue:
                break
            cur = nxt
        # cur is the first regular coupon >= step? Shift first_cpn cleanly
        if stub_kind == "front_short":
            first_cpn = add_months(cur, step, end_of_month=anchor_eom)
            shifted_issue = first_cpn - timedelta(days=max(15, min(60, step * 15)))
            if shifted_issue < first_cpn < mat:
                return shifted_issue, first_cpn, None
        else:
            # Front long stub: > 1 regular period between issue and first_cpn
            first_cpn = add_months(cur, step, end_of_month=anchor_eom)
            shifted_issue = add_months(first_cpn, -step, end_of_month=anchor_eom) - timedelta(
                days=20
            )
            if shifted_issue < first_cpn < mat:
                return shifted_issue, first_cpn, None
    elif stub_kind in ("back_short", "back_long"):
        if stub_kind == "back_short":
            pen = mat - timedelta(days=max(15, min(50, step * 15)))
        else:
            pen = add_months(mat, -step, end_of_month=anchor_eom) - timedelta(days=20)
        if issue < pen < mat:
            return issue, None, pen
    return issue, None, None


def test_quantlib_parity_seeded_universe() -> None:
    """Verify |clean|, |accrued| < 1e-8 and |ytm| < 1e-10 vs QuantLib across conventions."""
    profile = os.getenv("BONDSMITH_TEST_PROFILE", "quick")
    n_bonds = 2000 if profile == "full" else 200
    rng = random.Random(20261204)

    day_counts = [
        "ACT/365F",
        "ACT/360",
        "30/360_US",
        "30/360_US_SIA",
        "30E/360",
        "ACT/ACT_ICMA",
        "ACT/ACT_ISDA",
    ]
    freqs = [1, 2, 4, 12]
    bdcs = ["Unadjusted", "Following", "ModifiedFollowing", "Preceding"]
    cal_names = ["WeekendsOnly", "IN_NSE", "US_SIFMA"]
    stub_cycle = ["none", "front_short", "front_long", "back_short", "back_long"]

    ql_cals = {name: _to_ql_calendar(name) for name in cal_names}

    per_conv_stats: dict[str, dict[str, Any]] = {
        dcc: {"count": 0, "clean_errors": [], "accrued_errors": [], "ytm_errors": []}
        for dcc in day_counts
    }
    coverage: dict[str, Any] = {
        "by_calendar": dict.fromkeys(cal_names, 0),
        "eom_true": 0,
        "eom_false": 0,
        "month_end_or_day_29_30_31_maturities": 0,
        "feb_28_or_29_maturities": 0,
        "last_40_days_settlements": 0,
        "coupon_date_settlements": 0,
        "front_short_stubs": 0,
        "front_long_stubs": 0,
        "back_short_stubs": 0,
        "back_long_stubs": 0,
        "zero_coupon_bonds": 0,
    }

    for i in range(n_bonds):
        is_zero = i % 10 == 9
        dcc = (
            rng.choice(["ACT/365F", "ACT/360", "30/360_US", "30E/360", "ACT/ACT_ISDA"])
            if is_zero
            else day_counts[i % len(day_counts)]
        )
        freq = 0 if is_zero else freqs[(i // len(day_counts)) % len(freqs)]
        bdc = bdcs[i % len(bdcs)]
        cal_name = cal_names[i % len(cal_names)]
        ql_cal = ql_cals[cal_name]

        issue = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3650))
        years = rng.randint(2, 30)
        eom = bool(i % 2 == 0)
        mat = _make_maturity_with_day(rng, issue, years, i)

        stub_req = "none" if (is_zero or i % 4 != 1) else stub_cycle[1 + ((i // 4) % 4)]
        issue, first_cpn, pen_cpn = _apply_stub_dates(
            stub_kind=stub_req, issue=issue, mat=mat, freq=freq, eom=eom
        )
        if first_cpn is not None and pen_cpn is None:
            actual_stub = "front_short" if stub_req == "front_short" else "front_long"
        elif pen_cpn is not None and first_cpn is None:
            actual_stub = "back_short" if stub_req == "back_short" else "back_long"
        else:
            actual_stub = "none"

        cpn = 0.0 if is_zero else rng.randint(0, 1500) / 10000.0
        ytm = rng.randint(50, 1600) / 10000.0

        bond = TermSheet(
            bond_id=f"QL-{i:04d}",
            face_value=100.0,
            issue_date=issue,
            first_coupon_date=first_cpn,
            penultimate_coupon_date=pen_cpn,
            maturity_date=mat,
            coupon_type=CouponType.ZERO if is_zero else CouponType.FIXED,
            coupon_rate=cpn,
            frequency=freq,
            day_count=dcc,
            business_day_convention=bdc,
            calendar=cal_name,
            end_of_month=eom,
        )

        cfs = generate_schedule(bond)
        final_pay_date = cfs[-1].payment_date

        # Choose settlement: cover coupon payment dates, last 40 days, and general dates
        max_settle = min(mat, final_pay_date - timedelta(days=1))
        settle_mode = i % 7
        if not is_zero and settle_mode == 0 and len(cfs) > 2:
            candidate = cfs[len(cfs) // 2].payment_date
            settle = min(candidate, max_settle)
        elif settle_mode == 1 and (max_settle - issue).days > 45:
            days_before_mat = rng.randint(0, 39)
            settle = max_settle - timedelta(days=days_before_mat)
        else:
            span_days = max(1, (max_settle - issue).days)
            settle = issue + timedelta(days=rng.randint(0, span_days))

        if settle > max_settle:
            settle = max_settle

        ql_issue = _to_ql_date(issue)
        ql_mat = _to_ql_date(mat)
        ql_settle = _to_ql_date(settle)
        ql_dc = _to_ql_daycount(dcc)

        if is_zero:
            ql_bond: Any = ql.ZeroCouponBond(0, ql_cal, 100.0, ql_mat, _QL_BDC[bdc])
            ql_freq = ql.Annual
        else:
            ql_fc = _to_ql_date(first_cpn) if first_cpn is not None else ql.Date()
            ql_pc = _to_ql_date(pen_cpn) if pen_cpn is not None else ql.Date()
            ql_sched = ql.Schedule(
                ql_issue,
                ql_mat,
                ql.Period(_QL_FREQ[freq]),
                ql.NullCalendar(),
                ql.Unadjusted,
                ql.Unadjusted,
                ql.DateGeneration.Backward,
                eom,
                ql_fc,
                ql_pc,
            )
            ql_bond = ql.FixedRateBond(
                0, 100.0, ql_sched, [cpn], ql_dc, _QL_BDC[bdc], 100.0, ql.Date(), ql_cal
            )
            ql_freq = _QL_FREQ[freq]

        ql_clean = float(ql_bond.cleanPrice(ytm, ql_dc, ql.Compounded, ql_freq, ql_settle))
        ql_acc = float(ql_bond.accruedAmount(ql_settle))
        ql_ytm = float(
            ql_bond.bondYield(
                ql.BondPrice(ql_clean, ql.BondPrice.Clean),
                ql_dc,
                ql.Compounded,
                ql_freq,
                ql_settle,
                1e-13,
                200,
            )
        )

        bs_res = price_bond(bond, settle, ytm=ytm)
        bs_ytm = solve_ytm(bond, settle, clean_price=ql_clean, tol=1e-13).ytm

        clean_err = abs(bs_res.clean_price - ql_clean)
        acc_err = abs(bs_res.accrued_interest - ql_acc)
        ytm_err = abs(bs_ytm - ql_ytm)

        assert clean_err < 1e-8, (
            f"{bond.bond_id} {dcc} freq={freq} cal={cal_name} stub={actual_stub} "
            f"eom={eom} mat={mat} settle={settle} clean_err={clean_err}"
        )
        assert acc_err < 1e-8, (
            f"{bond.bond_id} {dcc} freq={freq} cal={cal_name} stub={actual_stub} acc_err={acc_err}"
        )
        assert ytm_err < 1e-10, f"{bond.bond_id} {dcc} freq={freq} cal={cal_name} ytm_err={ytm_err}"

        st_d = per_conv_stats[dcc]
        st_d["count"] += 1
        st_d["clean_errors"].append(clean_err)
        st_d["accrued_errors"].append(acc_err)
        st_d["ytm_errors"].append(ytm_err)

        coverage["by_calendar"][cal_name] += 1
        coverage["eom_true" if eom else "eom_false"] += 1
        if mat.day >= 29 or mat.day == py_calendar.monthrange(mat.year, mat.month)[1]:
            coverage["month_end_or_day_29_30_31_maturities"] += 1
        if mat.month == 2 and mat.day in (28, 29):
            coverage["feb_28_or_29_maturities"] += 1
        if (final_pay_date - settle).days <= 40:
            coverage["last_40_days_settlements"] += 1
        if any(cf.payment_date == settle for cf in cfs):
            coverage["coupon_date_settlements"] += 1
        if actual_stub != "none":
            coverage[f"{actual_stub}_stubs"] += 1
        if is_zero:
            coverage["zero_coupon_bonds"] += 1

    # Ensure every calendar and edge category was genuinely exercised
    assert all(c > 0 for c in coverage["by_calendar"].values())
    assert coverage["month_end_or_day_29_30_31_maturities"] > 0
    assert coverage["feb_28_or_29_maturities"] > 0
    assert coverage["last_40_days_settlements"] > 0
    assert coverage["coupon_date_settlements"] > 0
    assert coverage["front_short_stubs"] > 0
    assert coverage["front_long_stubs"] > 0
    assert coverage["back_short_stubs"] > 0
    assert coverage["back_long_stubs"] > 0
    assert coverage["zero_coupon_bonds"] > 0
    _ = BDC_REGISTRY  # ensure imported symbol referenced

    report: dict[str, Any] = {
        "profile": profile,
        "total_bonds": n_bonds,
        "quantlib_version": ql.__version__,
        "max_clean_abs_error": max(max(v["clean_errors"]) for v in per_conv_stats.values()),
        "max_accrued_abs_error": max(max(v["accrued_errors"]) for v in per_conv_stats.values()),
        "max_ytm_abs_error": max(max(v["ytm_errors"]) for v in per_conv_stats.values()),
        "feature_coverage": coverage,
        "excluded_conventions": {
            "ACT/365L": (
                "ISDA 2006 §4.16(d) uses 366 whenever end.year is leap for non-annual frequencies; "
                "QuantLib 1.44 lacks an equivalent (ActualActual.AFB checks Feb 29 containment "
                "regardless of frequency). Verified via unit tests and 50-digit Decimal oracle."
            )
        },
        "per_convention": {
            dcc: {
                "count": v["count"],
                "max_clean_abs_error": max(v["clean_errors"]),
                "mean_clean_abs_error": sum(v["clean_errors"]) / v["count"],
                "max_accrued_abs_error": max(v["accrued_errors"]),
                "mean_accrued_abs_error": sum(v["accrued_errors"]) / v["count"],
                "max_ytm_abs_error": max(v["ytm_errors"]),
                "mean_ytm_abs_error": sum(v["ytm_errors"]) / v["count"],
            }
            for dcc, v in per_conv_stats.items()
        },
    }
    out_report_path = PARITY_REPORT_PATH if profile == "full" else PARITY_REPORT_QUICK_PATH
    if out_report_path.parent.is_dir() and os.access(out_report_path.parent, os.W_OK):
        with out_report_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(report, indent=2) + "\n")
