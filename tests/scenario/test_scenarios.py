"""Unit, Taylor error-decay, CLI, and holdout tests for curve shock scenarios."""

from __future__ import annotations

import json
import os
import random
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.domain import TermSheet
from bondsmith.scenarios import CurveShock, parse_shock_spec, run_scenario
from bondsmith.sim import sample_base_curve, simulate_universe


def _sample_portfolio() -> list[TermSheet]:
    return [
        TermSheet(
            bond_id="SC_2Y",
            issue_date=date(2025, 12, 4),
            maturity_date=date(2028, 12, 4),
            coupon_rate=0.068,
            frequency=2,
            day_count="30/360_US",
        ),
        TermSheet(
            bond_id="SC_10Y",
            issue_date=date(2025, 12, 4),
            maturity_date=date(2036, 12, 4),
            coupon_rate=0.073,
            frequency=2,
            day_count="30/360_US",
        ),
        TermSheet(
            bond_id="SC_20Y",
            issue_date=date(2025, 12, 4),
            maturity_date=date(2046, 12, 4),
            coupon_rate=0.076,
            frequency=2,
            day_count="ACT/ACT_ICMA",
        ),
    ]


def test_zero_bp_shock_produces_zero_pnl() -> None:
    """0 bp parallel shock leaves portfolio PV unchanged with zero approx error."""
    settle = date(2026, 12, 4)
    curve = sample_base_curve(settle)
    portfolio = _sample_portfolio()

    res = run_scenario(portfolio, curve, CurveShock(name="zero", magnitude_bps=0.0), settle)
    assert res.pnl_full_reval == pytest.approx(0.0, abs=1e-12)
    assert res.pnl_dur_conv_approx == pytest.approx(0.0, abs=1e-12)
    assert res.approx_error == pytest.approx(0.0, abs=1e-12)
    assert res.shocked_portfolio_pv == pytest.approx(res.base_portfolio_pv, abs=1e-12)


def test_duration_convexity_error_decays_cubic_in_shock_size() -> None:
    """Approximation residual |approx - full_reval| decays ~O(dy^3) (roughly 8x per halving)."""
    settle = date(2026, 12, 4)
    curve = sample_base_curve(settle)
    portfolio = _sample_portfolio()

    err_400 = abs(run_scenario(portfolio, curve, parse_shock_spec("+400bp"), settle).approx_error)
    err_200 = abs(run_scenario(portfolio, curve, parse_shock_spec("+200bp"), settle).approx_error)
    err_100 = abs(run_scenario(portfolio, curve, parse_shock_spec("+100bp"), settle).approx_error)
    err_50 = abs(run_scenario(portfolio, curve, parse_shock_spec("+50bp"), settle).approx_error)

    assert err_400 > err_200 > err_100 > err_50 > 0.0
    # Halving delta_y scales cubic remainder ~8x (allow 6.0x..10.5x range across composite YTM)
    assert 6.0 < (err_400 / err_200) < 10.5
    assert 6.0 < (err_200 / err_100) < 10.5
    assert 6.0 < (err_100 / err_50) < 10.5


def test_non_parallel_shocks_and_spread_widening() -> None:
    """Steepener, flattener, butterfly, and spread widening revalue all portfolio bonds."""
    settle = date(2026, 12, 4)
    curve = sample_base_curve(settle)
    portfolio = _sample_portfolio()

    for spec in ("steepener:+100bp", "flattener:+100bp", "butterfly:+80bp", "spread:+150bp"):
        shock = parse_shock_spec(spec)
        res = run_scenario(portfolio, curve, shock, settle, nominals=[100.0, 200.0, 150.0])
        assert len(res.bond_impacts) == 3
        assert sum(imp.pnl_full_reval for imp in res.bond_impacts) == pytest.approx(
            res.pnl_full_reval, abs=1e-10
        )

    # Spread widening lowers portfolio PV strictly
    spread_res = run_scenario(portfolio, curve, parse_shock_spec("spread:+150bp"), settle)
    assert spread_res.pnl_full_reval < 0.0


def test_scenario_cli_and_run_outputs(tmp_path: Path) -> None:
    """CLI `bondsmith scenario` and `bondsmith run` emit demand.json and scenario.json cleanly."""
    repo_root = Path(__file__).resolve().parents[2]
    ts_json = repo_root / "data" / "sample" / "term_sheets" / "04_us_tsy_5y.json"
    curve_csv = repo_root / "data" / "sample" / "curve_par.csv"
    out_sc = tmp_path / "scenario_out.json"

    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "scenario",
            str(ts_json),
            "--shock",
            "+200bp",
            "--curve",
            str(curve_csv),
            "--settle",
            "2026-12-04",
            "--out",
            str(out_sc),
        ],
    )
    assert res.exit_code == 0
    assert out_sc.is_file()
    sc_payload = json.loads(out_sc.read_text(encoding="utf-8"))
    assert sc_payload["pnl_full_reval"] < 0.0

    # `bondsmith run` emits demand.json + scenario.json with deterministic output_hash
    mini_in = tmp_path / "mini_sample"
    simulate_universe(n=10, seed=42, out_dir=mini_in, include_chaos=False)
    run_out = tmp_path / "sample_run_out"
    run_out2 = tmp_path / "sample_run_out2"
    r_run = runner.invoke(app, ["run", "--input", str(mini_in), "--out", str(run_out)])
    r_run2 = runner.invoke(app, ["run", "--input", str(mini_in), "--out", str(run_out2)])
    assert r_run.exit_code == 0 and r_run2.exit_code == 0
    assert (run_out / "demand.json").is_file()
    assert (run_out / "scenario.json").is_file()
    h1 = (run_out / "output_hash.txt").read_text(encoding="utf-8").strip()
    h2 = (run_out2 / "output_hash.txt").read_text(encoding="utf-8").strip()
    assert len(h1) == 64 and h1 == h2


def test_scenario_holdout_seed() -> None:
    """Scenario engine handles unseen holdout-seed bonds cleanly."""
    seed = int(os.getenv("BONDSMITH_HOLDOUT_SEED", "987654"))
    rng = random.Random(seed)
    settle = date(2026, 12, 4)
    curve = sample_base_curve(settle)
    bonds = [
        TermSheet(
            bond_id=f"H_SC_{i}",
            issue_date=date(2024, 6, 15),
            maturity_date=date(2024 + rng.randint(4, 25), 6, 15),
            coupon_rate=round(rng.uniform(0.04, 0.11), 4),
            frequency=rng.choice([1, 2, 4]),
            day_count="30/360_US",
        )
        for i in range(10)
    ]
    res = run_scenario(bonds, curve, parse_shock_spec("-100bp"), settle)
    assert res.pnl_full_reval > 0.0
