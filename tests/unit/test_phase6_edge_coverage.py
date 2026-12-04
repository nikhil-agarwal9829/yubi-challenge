"""Targeted edge, error-guard, and branch tests raising suite coverage >= 90%."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.conventions.calendar import CALENDAR_REGISTRY
from bondsmith.conventions.day_count import add_months
from bondsmith.curves import bootstrap_curve, bootstrap_from_bonds
from bondsmith.curves.interpolation import (
    INTERPOLATION_REGISTRY,
    MonotoneConvexInterpolator,
    evaluate_discount_factor,
    evaluate_zero_rate,
)
from bondsmith.curves.zspread import compute_zspread
from bondsmith.domain import AmortisationStep, CouponType, CurvePoint, RecordKind, TermSheet
from bondsmith.domain.errors import ConvergenceError, IngestionError, ValidationError
from bondsmith.ingest.normalise import (
    normalise_bdc,
    normalise_boolean,
    normalise_coupon_type,
    normalise_date,
    normalise_day_count,
    normalise_frequency,
    normalise_rate,
    normalise_tenor,
    parse_decimal_with_meta,
)
from bondsmith.ingest.sniffer import detect_format, detect_record_kind, sniff_csv_delimiter
from bondsmith.output import write_lf_text
from bondsmith.pricing import decimal_price_from_yield
from bondsmith.pricing.ytm import _brent_solve, solve_ytm_from_times


def test_sniffer_formats_delimiters_and_errors(tmp_path: Path) -> None:
    """Sniffer handles format hints, extensionless magic bytes, quoted delimiters, and errors."""
    assert detect_format(Path("x"), format_hint="YML") == "yaml"
    assert detect_format(Path("x"), format_hint=".ndjson") == "jsonl"
    with pytest.raises(IngestionError):
        detect_format(Path("x"), format_hint="parquet")
    with pytest.raises(IngestionError):
        detect_format(tmp_path / "does_not_exist")

    no_ext_xlsx = tmp_path / "blob_xlsx"
    no_ext_xlsx.write_bytes(b"PK\x03\x04dummy")
    assert detect_format(no_ext_xlsx) == "xlsx"

    no_ext_bin = tmp_path / "blob_bin"
    no_ext_bin.write_bytes(b"\xff\xfe\x00\x80")
    with pytest.raises(IngestionError):
        detect_format(no_ext_bin)

    no_ext_empty = tmp_path / "blob_empty"
    no_ext_empty.write_text("   ", encoding="utf-8")
    with pytest.raises(IngestionError):
        detect_format(no_ext_empty)

    no_ext_jsonl = tmp_path / "blob_jsonl"
    no_ext_jsonl.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")
    assert detect_format(no_ext_jsonl) == "jsonl"

    no_ext_json = tmp_path / "blob_json"
    no_ext_json.write_text('{"a": 1}', encoding="utf-8")
    assert detect_format(no_ext_json) == "json"

    no_ext_tsv = tmp_path / "blob_tsv"
    no_ext_tsv.write_text("a\tb\n1\t2\n", encoding="utf-8")
    assert detect_format(no_ext_tsv) == "tsv"

    no_ext_csv = tmp_path / "blob_csv"
    no_ext_csv.write_text("a;b\n1;2\n", encoding="utf-8")
    assert detect_format(no_ext_csv) == "csv"

    no_ext_yaml = tmp_path / "blob_yaml"
    no_ext_yaml.write_text("bond_id: B1\n", encoding="utf-8")
    assert detect_format(no_ext_yaml) == "yaml"

    no_ext_unk = tmp_path / "blob_unk"
    no_ext_unk.write_text("just plain text without structure", encoding="utf-8")
    with pytest.raises(IngestionError):
        detect_format(no_ext_unk)

    # Quoted commas ignored vs unquoted semicolons
    assert sniff_csv_delimiter('\n"a,b,c";d;e\n') == ";"
    assert sniff_csv_delimiter("") == ","
    assert detect_record_kind(["bond_id"], explicit=RecordKind.QUOTE) == RecordKind.QUOTE


def test_normalise_edge_formats_and_errors() -> None:
    """Decimal comma, booleans, dates, frequencies, conventions, and tenors validate properly."""
    assert parse_decimal_with_meta(Decimal("12.5")) == (Decimal("12.5"), False)
    with pytest.raises(ValueError):
        parse_decimal_with_meta(True)
    with pytest.raises(ValueError):
        parse_decimal_with_meta(Decimal("NaN"))
    with pytest.raises(ValueError):
        parse_decimal_with_meta(float("inf"))
    with pytest.raises(ValueError):
        parse_decimal_with_meta("12,34", allow_decimal_comma=False)

    assert normalise_rate(None) == (None, None, False)
    assert normalise_rate("1,5%", rate_unit="auto")[0] == pytest.approx(0.015)

    assert normalise_date(None) == (None, None, False)
    assert normalise_date(datetime(2026, 12, 4, 10, 30))[0] == date(2026, 12, 4)
    assert normalise_date(date(2026, 12, 4))[0] == date(2026, 12, 4)
    assert normalise_date(20261204)[0] == date(2026, 12, 4)
    assert normalise_date(46360)[0] == date(2026, 12, 4)
    assert normalise_date("46360")[0] == date(2026, 12, 4)
    assert normalise_date("2026-12-04T09:15:00Z")[0] == date(2026, 12, 4)
    assert normalise_date("2026/12/04")[0] == date(2026, 12, 4)
    assert normalise_date("25/12/2026", dayfirst=False)[0] == date(2026, 12, 25)
    assert normalise_date("04-Dec-2026")[0] == date(2026, 12, 4)
    with pytest.raises(ValueError):
        normalise_date(float("nan"))
    with pytest.raises(ValueError):
        normalise_date(99999999)
    with pytest.raises(ValueError):
        normalise_date("not-a-date")

    assert normalise_frequency(None) is None
    with pytest.raises(ValueError):
        normalise_frequency(True)
    with pytest.raises(ValueError):
        normalise_frequency("weekly")

    assert normalise_day_count(" ") is None
    with pytest.raises(ValueError):
        normalise_day_count("30/365_ALIEN")
    assert normalise_bdc(" ") is None
    with pytest.raises(ValueError):
        normalise_bdc("teleport")
    assert normalise_coupon_type(" ") is None
    with pytest.raises(ValueError):
        normalise_coupon_type("exotic_rainbow")

    assert normalise_boolean(None) is None
    assert normalise_boolean(1) is True
    assert normalise_boolean(0) is False
    assert normalise_boolean("YES") is True
    assert normalise_boolean("no") is False
    with pytest.raises(ValueError):
        normalise_boolean(2)
    with pytest.raises(ValueError):
        normalise_boolean("maybe")

    assert normalise_tenor("91D") == pytest.approx(91.0 / 365.0)
    assert normalise_tenor(1.5) == pytest.approx(1.5)
    assert normalise_tenor("5.0") == pytest.approx(5.0)
    with pytest.raises(ValueError):
        normalise_tenor(0.0)
    with pytest.raises(ValueError):
        normalise_tenor("bad_tenor")


def test_ytm_brent_solver_and_decimal_amortising_exdiv() -> None:
    """Cover _brent_solve paths, deep-discount/Brent fallback, and Decimal amortising/ex-div."""
    # Direct _brent_solve root, endpoint hits, and bracket errors
    y, iters = _brent_solve([1.0, 2.0], [7.0, 107.0], 100.0, 1.0, 0.01, 0.15)
    assert y == pytest.approx(0.07, abs=1e-11)
    assert iters >= 1
    assert _brent_solve([1.0], [105.0], 100.0, 1.0, 0.05, 0.15) == (0.05, 0)
    assert _brent_solve([1.0], [105.0], 105.0, 1.0, -0.05, 0.0) == (0.0, 0)
    with pytest.raises(ConvergenceError):
        _brent_solve([1.0], [105.0], 100.0, 1.0, 0.10, 0.20)
    with pytest.raises(ConvergenceError):
        _brent_solve([1.0], [105.0], 100.0, 1.0, 0.0, 0.20, max_iter=1)
    with pytest.raises(ConvergenceError):
        solve_ytm_from_times([1.0], [0.0], 100.0, 1)

    # Zero-newton-iters forces Brent fallback in solve_ytm_from_times
    brent_res = solve_ytm_from_times([1.0, 2.0], [5.0, 105.0], 98.0, 2, max_newton_iter=0)
    assert brent_res.method == "brent"
    assert brent_res.ytm > 0.05

    # Amortising + ex-dividend Decimal oracle parity + domain error
    amort_bond = TermSheet(
        bond_id="AMORT_EXDIV",
        face_value=100.0,
        issue_date=date(2024, 1, 15),
        maturity_date=date(2028, 1, 15),
        coupon_type=CouponType.AMORTISING,
        coupon_rate=0.08,
        frequency=2,
        day_count="ACT/365F",
        business_day_convention="Unadjusted",
        ex_coupon_days=10,
        amortisation_schedule=[
            AmortisationStep(date=date(2026, 1, 15), principal_pct=0.25),
            AmortisationStep(date=date(2027, 1, 15), principal_pct=0.25),
            AmortisationStep(date=date(2028, 1, 15), principal_pct=0.50),
        ],
    )
    dc_clean, dc_dirty, dc_acc = decimal_price_from_yield(amort_bond, date(2027, 7, 10), 0.075)
    assert dc_acc < Decimal("0")  # inside 10-day ex-dividend window before 2027-07-15
    assert dc_dirty < dc_clean

    with pytest.raises(ValueError):
        decimal_price_from_yield(amort_bond, date(2027, 7, 10), -2.5)


def test_curve_interpolation_bootstrap_and_zspread_edge_cases(tmp_path: Path) -> None:
    """Cover interpolation boundaries/errors, bootstrap DF/zero/bond paths, and LF writer."""
    cal = CALENDAR_REGISTRY.get("WeekendsOnly")
    assert not cal.is_business_day(date(2026, 12, 5))

    for name in ("linear_zero", "log_linear_df", "monotone_convex", "natural_cubic_zero"):
        interp = INTERPOLATION_REGISTRY.get(name)
        with pytest.raises(ValidationError):
            interp.zero_rate(1.0, [], [], [])

    # Single/2-point curves & MonotoneConvex extrapolation beyond last knot
    mc = MonotoneConvexInterpolator()
    assert mc.zero_rate(0.0, [2.0], [0.06], [0.88692]) == pytest.approx(0.06)
    assert mc.zero_rate(5.0, [2.0], [0.06], [0.88692]) == pytest.approx(0.06)
    z_far = evaluate_zero_rate(15.0, [1.0, 5.0], [0.06, 0.07], [0.9417, 0.7046], "monotone_convex")
    assert z_far > 0.06
    assert evaluate_discount_factor(0.0, [1.0], [0.06], [0.94]) == 1.0
    assert (
        evaluate_zero_rate(1.5, [1.0, 3.0], [0.06, 0.07], [0.94, 0.81], "natural_cubic_zero") > 0.06
    )

    # Bootstrap validation & DF / zero-rate input modes + bootstrap_from_bonds
    as_of = date(2026, 12, 4)
    with pytest.raises(ValidationError):
        bootstrap_curve([], as_of_date=as_of)
    with pytest.raises(ValidationError):
        bootstrap_curve(
            [
                CurvePoint(as_of_date=as_of, tenor_years=1.0, zero_rate=0.06),
                CurvePoint(as_of_date=as_of, tenor_years=1.0, zero_rate=0.065),
            ]
        )

    df_curve = bootstrap_curve(
        [
            CurvePoint(as_of_date=as_of, tenor_years=0.5, discount_factor=0.97),
            CurvePoint(as_of_date=as_of, tenor_years=2.0, zero_rate=0.068),
        ],
        interpolation="log_linear_df",
    )
    assert len(df_curve.points) == 2

    b_short = TermSheet(
        bond_id="BB_1Y",
        issue_date=as_of,
        maturity_date=add_months(as_of, 12),
        coupon_rate=0.068,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    b_long = TermSheet(
        bond_id="BB_3Y",
        issue_date=as_of,
        maturity_date=add_months(as_of, 36),
        coupon_rate=0.072,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    curve_b = bootstrap_from_bonds([(b_short, 100.0), (b_long, 100.0)], as_of_date=as_of)
    assert len(curve_b.points) == 2
    assert compute_zspread(b_long, as_of, curve_b, dirty_price=100.0) == pytest.approx(
        0.0, abs=1e-7
    )
    with pytest.raises(ValidationError):
        compute_zspread(b_long, as_of, curve_b)
    with pytest.raises(ValidationError):
        compute_zspread(b_long, as_of, curve_b, clean_price=100.0, dirty_price=100.0)
    with pytest.raises(ConvergenceError):
        compute_zspread(b_long, as_of, curve_b, dirty_price=-1.0)

    # output.py write_lf_text strips CRLF -> LF cleanly
    lf_out = tmp_path / "lf_check.txt"
    write_lf_text(lf_out, "line1\r\nline2\r\n")
    assert lf_out.read_bytes() == b"line1\nline2\n"


def test_cli_error_exits_and_simulate_no_chaos(tmp_path: Path) -> None:
    """Cover CLI error exit codes and simulate --no-chaos branch."""
    runner = CliRunner()
    bad_file = tmp_path / "missing.csv"
    assert runner.invoke(app, ["ingest", str(bad_file)]).exit_code != 0
    assert runner.invoke(app, ["price", str(bad_file)]).exit_code != 0
    assert runner.invoke(app, ["yield", str(bad_file), "--clean-price", "100"]).exit_code != 0
    assert runner.invoke(app, ["cashflows", str(bad_file)]).exit_code != 0

    bad_mode = tmp_path / "empty.csv"
    bad_mode.write_text("investor_id,bid_price,quantity\nA,100,10\n", encoding="utf-8")
    r_dm = runner.invoke(app, ["demand", str(bad_mode), "--issue-size", "5", "--mode", "bad"])
    assert r_dm.exit_code == 2

    bad_ts = tmp_path / "no_ts.csv"
    bad_ts.write_text("x,y\n1,2\n", encoding="utf-8")
    r_sc = runner.invoke(app, ["scenario", str(bad_ts)])
    assert r_sc.exit_code == 1

    sim_out = tmp_path / "sim_nc"
    r_sim = runner.invoke(
        app, ["simulate", "--n", "10", "--seed", "7", "--no-chaos", "--out", str(sim_out)]
    )
    assert r_sim.exit_code == 0
    assert not (sim_out / "messy").exists()
