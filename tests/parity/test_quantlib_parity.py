"""Differential parity tests comparing Bondsmith against QuantLib oracle."""

from __future__ import annotations

import json
import os
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

ql = pytest.importorskip("QuantLib")

from bondsmith.domain import TermSheet  # noqa: E402
from bondsmith.pricing import price_bond, solve_ytm  # noqa: E402

PARITY_REPORT_PATH = Path(__file__).resolve().parents[2] / "benchmarks" / "parity_report.json"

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


def _to_ql_daycount(dcc_name: str, ql_sched: Any) -> Any:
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
        _ = ql_sched
        return ql.ActualActual(ql.ActualActual.ISMA)
    if dcc_name == "ACT/ACT_ISDA":
        return ql.ActualActual(ql.ActualActual.ISDA)
    raise ValueError(f"Unsupported parity day count: {dcc_name}")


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

    per_conv_stats: dict[str, dict[str, Any]] = {
        dcc: {"count": 0, "clean_errors": [], "accrued_errors": [], "ytm_errors": []}
        for dcc in day_counts
    }

    ql_cal = ql.WeekendsOnly()
    for i in range(n_bonds):
        dcc = day_counts[i % len(day_counts)]
        freq = freqs[(i // len(day_counts)) % len(freqs)]
        bdc = bdcs[i % len(bdcs)]

        issue = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3650))
        years = rng.randint(1, 35)
        mat = date(issue.year + years, issue.month, min(issue.day, 28))
        cpn = rng.randint(0, 1500) / 10000.0
        ytm = rng.randint(50, 1600) / 10000.0
        eom = bool(i % 5 == 0)

        span_days = (mat - issue).days
        settle = issue + timedelta(days=rng.randint(0, max(1, span_days - 40)))

        bond = TermSheet(
            bond_id=f"QL-{i:04d}",
            face_value=100.0,
            issue_date=issue,
            maturity_date=mat,
            coupon_rate=cpn,
            frequency=freq,
            day_count=dcc,
            business_day_convention=bdc,
            calendar="WeekendsOnly",
            end_of_month=eom,
        )

        ql_issue = _to_ql_date(issue)
        ql_mat = _to_ql_date(mat)
        ql_settle = _to_ql_date(settle)
        ql_sched = ql.Schedule(
            ql_issue,
            ql_mat,
            ql.Period(_QL_FREQ[freq]),
            ql.NullCalendar(),
            ql.Unadjusted,
            ql.Unadjusted,
            ql.DateGeneration.Backward,
            eom,
        )
        ql_dc = _to_ql_daycount(dcc, ql_sched)
        ql_bond = ql.FixedRateBond(
            0, 100.0, ql_sched, [cpn], ql_dc, _QL_BDC[bdc], 100.0, ql.Date(), ql_cal
        )

        ql_clean = float(ql_bond.cleanPrice(ytm, ql_dc, ql.Compounded, _QL_FREQ[freq], ql_settle))
        ql_acc = float(ql_bond.accruedAmount(ql_settle))
        ql_ytm = float(
            ql_bond.bondYield(
                ql.BondPrice(ql_clean, ql.BondPrice.Clean),
                ql_dc,
                ql.Compounded,
                _QL_FREQ[freq],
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

        assert clean_err < 1e-8, f"{bond.bond_id} {dcc} freq={freq} clean_err={clean_err}"
        assert acc_err < 1e-8, f"{bond.bond_id} {dcc} freq={freq} acc_err={acc_err}"
        assert ytm_err < 1e-10, f"{bond.bond_id} {dcc} freq={freq} ytm_err={ytm_err}"

        st_d = per_conv_stats[dcc]
        st_d["count"] += 1
        st_d["clean_errors"].append(clean_err)
        st_d["accrued_errors"].append(acc_err)
        st_d["ytm_errors"].append(ytm_err)

    report: dict[str, Any] = {
        "profile": profile,
        "total_bonds": n_bonds,
        "quantlib_version": ql.__version__,
        "max_clean_abs_error": max(max(v["clean_errors"]) for v in per_conv_stats.values()),
        "max_accrued_abs_error": max(max(v["accrued_errors"]) for v in per_conv_stats.values()),
        "max_ytm_abs_error": max(max(v["ytm_errors"]) for v in per_conv_stats.values()),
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
    if PARITY_REPORT_PATH.parent.is_dir() and os.access(PARITY_REPORT_PATH.parent, os.W_OK):
        PARITY_REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
