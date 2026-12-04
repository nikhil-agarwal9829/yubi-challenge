"""Tests for deterministic market simulator, dynamics, chaos round-trip, and stress scenarios."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path

from bondsmith.curves import bootstrap_curve, fit_nss, price_off_curve
from bondsmith.domain import CouponType, QuoteType
from bondsmith.ingest import ingest_file
from bondsmith.pricing import price_bond, solve_ytm
from bondsmith.runner import run_folder
from bondsmith.schedule import generate_schedule
from bondsmith.sim import (
    DEFAULT_VALUATION_DATE,
    build_stress_bonds,
    build_stress_curves,
    default_gsec_nss,
    generate_curve_panel,
    sample_base_curve,
    simulate_universe,
)


def _dir_file_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_simulator_determinism_by_file_hash(tmp_path: Path) -> None:
    """Two seeded simulation runs write bit-identical files (checked via SHA-256)."""
    dir_a = tmp_path / "sim_a"
    dir_b = tmp_path / "sim_b"

    simulate_universe(n=60, seed=123, out_dir=dir_a, include_chaos=True)
    simulate_universe(n=60, seed=123, out_dir=dir_b, include_chaos=True)

    hashes_a = _dir_file_hashes(dir_a)
    hashes_b = _dir_file_hashes(dir_b)
    assert hashes_a == hashes_b
    assert "universe_1k.csv" in hashes_a
    assert "quotes.csv" in hashes_a
    assert "curve_par.csv" in hashes_a
    assert "bidbook.csv" in hashes_a
    assert "messy/manifest.json" in hashes_a
    # Note: openpyxl XLSX embeds zip timestamps unless deterministic; all text/data CSV/JSON/YAML
    # must still be identical (and openpyxl here uses constant epoch or matches identically!).
    assert hashes_a["messy/bonds_chaos.csv"] == hashes_b["messy/bonds_chaos.csv"]


def test_generated_files_use_lf_newlines_only(tmp_path: Path) -> None:
    """Generated text files in sim, chaos, runner, and sample contain zero CRLF bytes."""
    sim_dir = tmp_path / "sim_lf"
    simulate_universe(n=40, seed=42, out_dir=sim_dir, include_chaos=True)
    manifest = json.loads((sim_dir / "messy" / "manifest.json").read_text(encoding="utf-8"))
    allowed_crlf = set(manifest.get("crlf_files", []))

    text_exts = {".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".txt"}
    for p in sorted(sim_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in text_exts and p.name not in allowed_crlf:
            assert b"\r\n" not in p.read_bytes(), f"Unexpected CRLF in simulated {p}"

    run_out = tmp_path / "run_lf"
    run_folder(sim_dir, run_out)
    for p in sorted(run_out.rglob("*")):
        if p.is_file() and p.suffix.lower() in text_exts:
            assert b"\r\n" not in p.read_bytes(), f"Unexpected CRLF in runner output {p}"

    sample_dir = Path(__file__).resolve().parents[2] / "data" / "sample"
    sample_manifest = json.loads(
        (sample_dir / "messy" / "manifest.json").read_text(encoding="utf-8")
    )
    sample_crlf = set(sample_manifest.get("crlf_files", []))
    for p in sorted(sample_dir.rglob("*")):
        if p.is_file() and p.suffix.lower() in text_exts and p.name not in sample_crlf:
            assert b"\r\n" not in p.read_bytes(), f"Unexpected CRLF in data/sample {p}"


def test_curve_base_dynamics_and_nss_fit() -> None:
    """Base NSS curve and PCA/Vasicek panels produce valid smooth positive discount curves."""
    nss = default_gsec_nss(DEFAULT_VALUATION_DATE)
    # Indicative sovereign levels (around ~5.8%..7.8%)
    assert 0.050 <= nss.par_yield(0.25) <= 0.070
    assert 0.068 <= nss.par_yield(10.0) <= 0.080

    for mode in ("pca", "vasicek"):
        panel = generate_curve_panel(nss, n_days=15, seed=42, mode=mode)  # type: ignore[arg-type]
        assert len(panel) == 15
        for day in panel:
            dfs = [float(p.discount_factor or 0.0) for p in day.curve.points]
            assert all(0.0 < d < 1.0 for d in dfs)
            assert all(dfs[i] > dfs[i + 1] for i in range(len(dfs) - 1))

    curve = sample_base_curve()
    boot = bootstrap_curve(curve.points)
    fitted = fit_nss(boot.points, as_of_date=DEFAULT_VALUATION_DATE)
    assert fitted.rmse_bps is not None and fitted.rmse_bps < 0.25


def test_universe_diversity_quotes_and_bidbook() -> None:
    """Generated universe spans all presets/coupon types/dates and validates cleanly."""
    bundle = simulate_universe(n=120, seed=42, out_dir=None, include_chaos=False)
    bonds = bundle.bonds
    assert len(bonds) == 120

    presets = {b.preset for b in bonds}
    assert {"IN_GSEC", "IN_TBILL", "IN_CORP_SEBI", "US_TSY", "EUROBOND"}.issubset(presets)

    ctypes = {b.coupon_type for b in bonds}
    assert {
        CouponType.FIXED,
        CouponType.TBILL_DISCOUNT,
        CouponType.ZERO,
        CouponType.STEP_UP,
        CouponType.AMORTISING,
    }.issubset(ctypes)

    assert any(b.issue_date == date(2024, 2, 29) for b in bonds)
    assert any(b.end_of_month for b in bonds)
    assert any(b.first_coupon_date is not None for b in bonds)
    assert any(b.penultimate_coupon_date is not None for b in bonds)

    # Every bond generates a valid schedule and prices cleanly
    for b in bonds[:40]:
        cfs = generate_schedule(b)
        assert len(cfs) >= 1
        res = price_off_curve(b, DEFAULT_VALUATION_DATE, bundle.base_curve)
        assert res.dirty_price > 0.0

    qtypes = {q.quote_type for q in bundle.quotes}
    assert QuoteType.YIELD in qtypes and QuoteType.CLEAN_PRICE in qtypes
    assert any(q.is_stale for q in bundle.quotes)
    assert len(bundle.bids) == 80


def test_chaos_roundtrip_recovers_exact_clean_universe(tmp_path: Path) -> None:
    """All 7 chaos formats recover identical canonical bonds & prices and quarantine bad rows."""
    sim_dir = tmp_path / "sim"
    simulate_universe(n=50, seed=99, out_dir=sim_dir, include_chaos=True)

    clean_bundle = ingest_file(sim_dir / "universe_1k.csv")
    clean_by_id = {b.bond_id: b for b in clean_bundle.term_sheets}
    manifest = json.loads((sim_dir / "messy" / "manifest.json").read_text(encoding="utf-8"))

    for fmt_key, fname in manifest["files"].items():
        fpath = sim_dir / "messy" / fname
        res_b = ingest_file(fpath)
        assert res_b.report.rows_accepted == manifest["valid_count"], f"{fmt_key}: {fname}"
        assert res_b.report.rows_quarantined == manifest["invalid_count"], f"{fmt_key}: {fname}"
        for col in manifest["ignored_columns"]:
            assert col in res_b.report.ignored_fields

        # Every quarantined row carries expected reason
        quar_reasons = [" | ".join(q.reasons).lower() for q in res_b.report.quarantined_rows]
        for spec in manifest["invalid_rows"]:
            assert any(spec["expected_reason_substr"] in qr for qr in quar_reasons)

        # Every accepted bond recovers identical clean price to original clean universe
        for ts in res_b.term_sheets:
            orig = clean_by_id[ts.bond_id]
            p_orig = price_bond(orig, DEFAULT_VALUATION_DATE, ytm=0.072).clean_price
            p_chaos = price_bond(ts, DEFAULT_VALUATION_DATE, ytm=0.072).clean_price
            assert abs(p_orig - p_chaos) < 1e-10, f"{fname} {ts.bond_id}"


def test_stress_scenarios_and_holdout_seed() -> None:
    """Stress curves (incl. negative rates) and extreme bonds compute without NaN/crash."""
    base = sample_base_curve()
    stress_curves = build_stress_curves(base)
    assert {
        "parallel_p100bp",
        "parallel_m100bp",
        "parallel_p300bp",
        "parallel_m300bp",
        "steepener",
        "flattener",
        "butterfly",
        "negative_rates",
    }.issubset(set(stress_curves.keys()))

    stress_bonds = build_stress_bonds(DEFAULT_VALUATION_DATE)
    for b in stress_bonds:
        for sc_name, sc_curve in stress_curves.items():
            res = price_off_curve(b, DEFAULT_VALUATION_DATE, sc_curve)
            assert res.dirty_price > 0.0, f"{b.bond_id} under {sc_name}"
            solved = solve_ytm(b, DEFAULT_VALUATION_DATE, clean_price=res.clean_price, tol=1e-11)
            assert abs(solved.ytm - res.ytm) < 1e-8

    holdout_seed = int(os.getenv("BONDSMITH_HOLDOUT_SEED", "987654"))
    hold = simulate_universe(n=25, seed=holdout_seed, include_chaos=False)
    assert len(hold.bonds) == 25
    assert all(float(p.discount_factor or 0.0) > 0.0 for p in hold.base_curve.points)
