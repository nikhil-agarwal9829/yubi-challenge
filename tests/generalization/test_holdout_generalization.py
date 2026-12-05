"""Anti-overfitting generalization tests on unseen seeds and unseen schemas."""

from __future__ import annotations

import json
import os
import random
from datetime import date, timedelta
from pathlib import Path

import pytest

from bondsmith.curves import bootstrap_curve, price_off_curve
from bondsmith.domain import CouponType, CurvePoint, TermSheet
from bondsmith.ingest import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing import price_bond, solve_ytm
from bondsmith.runner import run_folder


def _holdout_seed() -> int:
    raw = os.getenv("BONDSMITH_HOLDOUT_SEED", "987654")
    return int(raw)


def test_fresh_holdout_seed_determinism_and_invariants() -> None:
    """Generate a synthetic universe from BONDSMITH_HOLDOUT_SEED and verify model invariants."""
    seed = _holdout_seed()
    rng = random.Random(seed)

    base_issue = date(2020, 1, 15)
    bonds: list[TermSheet] = []
    for idx in range(50):
        issue = base_issue + timedelta(days=rng.randint(0, 1000))
        tenor_days = rng.choice([365, 730, 1825, 3650, 5475])
        mat = issue + timedelta(days=tenor_days)
        ctype = rng.choice([CouponType.FIXED, CouponType.ZERO])
        freq = 0 if ctype == CouponType.ZERO else rng.choice([1, 2, 4, 12])
        cpn = 0.0 if ctype == CouponType.ZERO else round(rng.uniform(0.02, 0.14), 6)
        bonds.append(
            TermSheet(
                bond_id=f"HOLD-{seed}-{idx:04d}",
                face_value=100.0,
                issue_date=issue,
                maturity_date=mat,
                coupon_type=ctype,
                coupon_rate=cpn,
                frequency=freq,
            )
        )

    digests_forward = {
        b.bond_id: sha256_hex(canonical_json_bytes(b.model_dump(mode="json"))) for b in bonds
    }
    shuffled = list(bonds)
    rng.shuffle(shuffled)
    digests_shuffled = {
        b.bond_id: sha256_hex(canonical_json_bytes(b.model_dump(mode="json"))) for b in shuffled
    }
    assert digests_forward == digests_shuffled
    assert len(digests_forward) == 50

    # Phase 3 pricing & YTM round-trip invariants on unseen holdout seed universe
    day_counts = [
        "ACT/365F",
        "ACT/360",
        "30/360_US",
        "30/360_US_SIA",
        "30E/360",
        "ACT/ACT_ICMA",
        "ACT/ACT_ISDA",
    ]
    for idx, b in enumerate(bonds[:20]):
        dcc = day_counts[idx % len(day_counts)]
        b_conv = b.model_copy(update={"day_count": dcc})
        settle = b_conv.issue_date + timedelta(days=90)
        y_true = round(rng.uniform(0.01, 0.15), 6)
        res = price_bond(b_conv, settle, ytm=y_true)
        assert res.dirty_price > 0.0
        assert res.accrued_interest >= 0.0
        assert res.modified_duration >= 0.0
        assert res.dv01 >= 0.0
        solved = solve_ytm(b_conv, settle, clean_price=res.clean_price, tol=1e-12)
        assert abs(solved.ytm - y_true) < 1e-9
        res_hi = price_bond(b_conv, settle, ytm=y_true + 0.005)
        assert res_hi.dirty_price < res.dirty_price


def test_unseen_holdout_schema_folder_run(tmp_path: Path) -> None:
    """Process data/holdout/unseen_schema.csv through real ingestion without crashing."""
    repo_root = Path(__file__).resolve().parents[2]
    holdout_csv = repo_root / "data" / "holdout" / "unseen_schema.csv"
    assert holdout_csv.is_file()

    # Ingest directly: unseen column names are ignored cleanly, never guessed/auto-applied
    bundle = ingest_file(holdout_csv)
    assert bundle.report.rows_read == 3
    assert len(bundle.report.ignored_fields) == 12
    assert bundle.report.rows_quarantined == 3

    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"

    report_a = run_folder(holdout_csv.parent, out_a)
    report_b = run_folder(holdout_csv.parent, out_b)

    assert report_a["files_processed"] == 1
    assert report_a["total_rows_read"] == 3
    assert report_a["output_sha256"] == report_b["output_sha256"]
    assert (out_a / "results.json").is_file()
    assert (out_a / "results.csv").is_file()
    assert (out_a / "ingestion_report.json").is_file()
    assert (out_a / "output_hash.txt").is_file()


def test_term_sheet_only_folder_fallback_determinism_and_warnings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Folder with only term sheets (no quotes/config/curve) prices via deterministic fallbacks."""
    monkeypatch.delenv("BONDSMITH_VALUATION_DATE", raising=False)
    monkeypatch.delenv("BONDSMITH_DEFAULT_YIELD", raising=False)

    in_dir = tmp_path / "termsheets_only"
    in_dir.mkdir()
    (in_dir / "bonds.csv").write_text(
        "ISIN,Cpn,Maturity,Issue,Freq,Basis\n"
        "IN0020260001,7.25%,2036-12-04,2024-12-04,2,30/360_US\n"
        "IN0020260002,6.80%,2031-06-15,2025-06-15,2,ACT/ACT_ICMA\n",
        encoding="utf-8",
        newline="\n",
    )

    out_1 = tmp_path / "out_1"
    out_2 = tmp_path / "out_2"
    rep_1 = run_folder(in_dir, out_1)
    rep_2 = run_folder(in_dir, out_2)

    assert rep_1["bonds_priced"] == 2
    assert rep_1["output_sha256"] == rep_2["output_sha256"]

    warnings_joined = "\n".join(rep_1["pricing_warnings"])
    assert "FALLBACK WARNING" in warnings_joined
    assert "valuation_date=2026-12-04" in warnings_joined
    assert "quote_source='default_yield'" in warnings_joined

    rows = json.loads((out_1 / "results.json").read_text(encoding="utf-8"))["results"]
    assert len(rows) == 2
    assert all(row["quote_source"] == "default_yield" for row in rows)
    assert all(row["settlement_date"] == "2026-12-04" for row in rows)
    assert all(row["clean_price"] > 0 for row in rows)


def test_folder_with_own_curve_prices_off_curve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Folder containing term sheets and a curve CSV uses curve as_of_date and price_off_curve."""
    monkeypatch.delenv("BONDSMITH_VALUATION_DATE", raising=False)
    monkeypatch.delenv("BONDSMITH_DEFAULT_YIELD", raising=False)

    in_dir = tmp_path / "with_curve"
    in_dir.mkdir()
    (in_dir / "bonds.csv").write_text(
        "bond_id,coupon_rate,issue_date,maturity_date,frequency,day_count\n"
        "C-BOND-1,7.20%,2024-11-15,2029-11-15,2,30/360_US\n"
        "C-BOND-2,7.60%,2024-11-15,2034-11-15,2,ACT/ACT_ICMA\n",
        encoding="utf-8",
        newline="\n",
    )
    (in_dir / "curve.csv").write_text(
        "as_of_date,tenor_years,par_yield\n"
        "2026-11-15,0.5,6.40%\n"
        "2026-11-15,1.0,6.65%\n"
        "2026-11-15,2.0,6.85%\n"
        "2026-11-15,5.0,7.15%\n"
        "2026-11-15,10.0,7.45%\n",
        encoding="utf-8",
        newline="\n",
    )

    out_dir = tmp_path / "out_curve"
    rep = run_folder(in_dir, out_dir)
    assert rep["bonds_priced"] == 2
    assert not any("default_sample_yield" in w for w in rep["pricing_warnings"])

    rows = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))["results"]
    assert all(row["settlement_date"] == "2026-11-15" for row in rows)
    assert all(row["quote_source"] == "curve" for row in rows)

    # Verify numerical exactness against direct bootstrap_curve + price_off_curve
    curve_pts = [
        CurvePoint(as_of_date=date(2026, 11, 15), tenor_years=0.5, par_yield=0.064),
        CurvePoint(as_of_date=date(2026, 11, 15), tenor_years=1.0, par_yield=0.0665),
        CurvePoint(as_of_date=date(2026, 11, 15), tenor_years=2.0, par_yield=0.0685),
        CurvePoint(as_of_date=date(2026, 11, 15), tenor_years=5.0, par_yield=0.0715),
        CurvePoint(as_of_date=date(2026, 11, 15), tenor_years=10.0, par_yield=0.0745),
    ]
    ref_curve = bootstrap_curve(
        curve_pts, as_of_date=date(2026, 11, 15), interpolation="monotone_convex"
    )
    ts1 = TermSheet(
        bond_id="C-BOND-1",
        issue_date=date(2024, 11, 15),
        maturity_date=date(2029, 11, 15),
        coupon_rate=0.072,
        frequency=2,
        day_count="30/360_US",
    )
    expected_1 = price_off_curve(ts1, date(2026, 11, 15), ref_curve)
    assert rows[0]["clean_price"] == pytest.approx(expected_1.clean_price, abs=1e-6)


def test_env_override_valuation_date_and_default_yield(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BONDSMITH_VALUATION_DATE and BONDSMITH_DEFAULT_YIELD override bundled fallbacks."""
    monkeypatch.setenv("BONDSMITH_VALUATION_DATE", "2026-12-10")
    monkeypatch.setenv("BONDSMITH_DEFAULT_YIELD", "8.0")

    in_dir = tmp_path / "env_only"
    in_dir.mkdir()
    (in_dir / "bonds.csv").write_text(
        "bond_id,coupon_rate,issue_date,maturity_date,frequency,day_count,business_day_convention\n"
        "ENV-1,8.0%,2026-12-10,2031-12-10,2,30/360_US,Unadjusted\n",
        encoding="utf-8",
        newline="\n",
    )
    out_dir = tmp_path / "out_env"
    rep = run_folder(in_dir, out_dir)
    assert rep["bonds_priced"] == 1
    rows = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))["results"]
    assert rows[0]["settlement_date"] == "2026-12-10"
    assert rows[0]["ytm"] == pytest.approx(0.08, abs=1e-8)
    assert rows[0]["quote_source"] == "default_yield"
    assert rows[0]["clean_price"] == pytest.approx(100.0, abs=1e-6)
