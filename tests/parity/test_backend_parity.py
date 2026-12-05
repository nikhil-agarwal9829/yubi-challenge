"""Backend parity tests (scalar vs numpy vs numba) across 2,000 bonds, sample data, and hashes."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.curves import bootstrap_curve
from bondsmith.domain import CouponType, TermSheet
from bondsmith.domain.errors import ConvergenceError, ValidationError
from bondsmith.pricing import (
    NUMBA_AVAILABLE,
    SCHEDULE_CACHE,
    default_batch_backend_name,
    prepare_cashflow_batch,
    price_batch,
    price_bond,
    resolve_backend,
    term_sheet_pricing_key,
    warmup_numba,
)
from bondsmith.pricing.numba_kernels import (
    _nb_brent_row,
    _nb_dirty_and_deriv_row,
    _nb_dirty_row,
    _nb_dirty_safe_row,
    _nb_ytm_row,
    numba_price_batch,
    numba_risk_batch,
    numba_ytm_batch,
)
from bondsmith.runner import run_folder
from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE, default_gsec_nss, sample_par_curve_points
from bondsmith.sim.quotes import generate_quotes
from bondsmith.sim.universe import generate_universe


def test_2000_bond_backend_parity_price_accrued_ytm_and_risk() -> None:
    """Scalar, numpy, and numba agree within 1e-12 across 250 (quick) / 2,000 (full) bonds."""
    warmup_numba()
    n_bonds = 2000 if os.getenv("BONDSMITH_TEST_PROFILE", "quick") == "full" else 250
    as_of = DEFAULT_VALUATION_DATE
    nss = default_gsec_nss(as_of)
    curve = bootstrap_curve(sample_par_curve_points(nss), as_of_date=as_of)
    bonds = generate_universe(n_bonds, seed=77, as_of_date=as_of)
    quotes = generate_quotes(bonds, curve, as_of_date=as_of, seed=77)
    ytms = [float(q.yield_rate if q.yield_rate is not None else 0.071) for q in quotes]

    pre = prepare_cashflow_batch(bonds, as_of, use_cache=True)
    res_scalar = price_batch(
        bonds, as_of, ytms=ytms, backend="scalar", precomputed=pre, compute_risk=True
    )
    res_numpy = price_batch(
        bonds, as_of, ytms=ytms, backend="numpy", precomputed=pre, compute_risk=True
    )
    res_numba = price_batch(
        bonds, as_of, ytms=ytms, backend="numba", precomputed=pre, compute_risk=True
    )

    backends_to_check = [res_numpy] + ([res_numba] if NUMBA_AVAILABLE else [])
    for other in backends_to_check:
        assert np.max(np.abs(other.clean_prices - res_scalar.clean_prices)) < 1e-12
        assert np.max(np.abs(other.dirty_prices - res_scalar.dirty_prices)) < 1e-12
        assert np.max(np.abs(other.accrued_interests - res_scalar.accrued_interests)) < 1e-12
        assert np.max(np.abs(other.modified_durations - res_scalar.modified_durations)) < 1e-12
        assert np.max(np.abs(other.convexities - res_scalar.convexities)) < 1e-12
        assert np.max(np.abs(other.dv01s - res_scalar.dv01s)) < 1e-12

    # Round-trip YTM parity from clean_prices across all 2,000 bonds
    clean_ref = res_scalar.clean_prices
    ytm_scalar = price_batch(
        bonds, as_of, clean_prices=clean_ref, backend="scalar", precomputed=pre, compute_risk=False
    )
    ytm_numpy = price_batch(
        bonds, as_of, clean_prices=clean_ref, backend="numpy", precomputed=pre, compute_risk=False
    )
    ytm_numba = price_batch(
        bonds, as_of, clean_prices=clean_ref, backend="numba", precomputed=pre, compute_risk=False
    )
    for other in [ytm_numpy] + ([ytm_numba] if NUMBA_AVAILABLE else []):
        assert np.max(np.abs(other.ytms - ytm_scalar.ytms)) < 1e-12
        assert np.max(np.abs(other.ytms - np.asarray(ytms))) < 1e-10


def test_sample_universe_output_hash_invariant_across_backends(tmp_path: Path) -> None:
    """Backend choice (scalar / numpy / numba) never changes data/sample output_sha256."""
    repo_root = Path(__file__).resolve().parents[2]
    sample_dir = repo_root / "data" / "sample"
    is_full = os.getenv("BONDSMITH_TEST_PROFILE", "quick") == "full"

    if is_full:
        hashes: dict[str, str] = {}
        for bname in ("scalar", "numpy", "numba"):
            rep = run_folder(sample_dir, tmp_path / bname, backend=bname)
            hashes[bname] = str(rep["output_sha256"])
        assert len(set(hashes.values())) == 1
    else:
        # Quick profile tests core sample subset across all 3 backends
        quick_sample = tmp_path / "quick_sample"
        quick_sample.mkdir()
        for fname in ("config.yaml", "quotes.csv", "curve_par.csv", "bidbook.csv"):
            (quick_sample / fname).write_bytes((sample_dir / fname).read_bytes())
        ts_dst = quick_sample / "term_sheets"
        ts_dst.mkdir()
        for fpath in sorted((sample_dir / "term_sheets").iterdir()):
            if fpath.is_file():
                (ts_dst / fpath.name).write_bytes(fpath.read_bytes())
        hashes = {}
        for bname in ("scalar", "numpy", "numba"):
            rep = run_folder(quick_sample, tmp_path / bname, backend=bname)
            hashes[bname] = str(rep["output_sha256"])
        assert len(set(hashes.values())) == 1


@given(
    coupon=st.integers(min_value=10, max_value=1200).map(lambda x: x / 10000.0),
    ytm=st.integers(min_value=50, max_value=1400).map(lambda x: x / 10000.0),
    freq=st.sampled_from([1, 2, 4]),
    years=st.integers(min_value=3, max_value=20),
)
def test_property_single_bond_and_hash_invariance_across_backends(
    coupon: float,
    ytm: float,
    freq: int,
    years: int,
) -> None:
    """Property check: scalar, numpy, and numba single-bond pricing agree identically."""
    issue = date(2024, 1, 15)
    mat = date(2024 + years, 1, 15)
    settle = date(2026, 6, 10)
    bond = TermSheet(
        bond_id="PROP_B",
        face_value=100.0,
        issue_date=issue,
        maturity_date=mat,
        coupon_rate=coupon,
        frequency=freq,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    r_sc = price_bond(bond, settle, ytm=ytm, backend="scalar")
    r_np = price_bond(bond, settle, ytm=ytm, backend="numpy")
    r_nb = price_bond(bond, settle, ytm=ytm, backend="numba")

    for r_other in (r_np, r_nb):
        assert abs(r_other.clean_price - r_sc.clean_price) < 1e-12
        assert abs(r_other.dirty_price - r_sc.dirty_price) < 1e-12
        assert abs(r_other.accrued_interest - r_sc.accrued_interest) < 1e-12
        assert abs(r_other.modified_duration - r_sc.modified_duration) < 1e-12
        assert round(r_other.clean_price, 8) == round(r_sc.clean_price, 8)


def test_schedule_cache_backend_selection_and_extreme_ytm_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify ScheduleCache hits/misses, BONDSMITH_BACKEND env selection, and batch edge cases."""
    SCHEDULE_CACHE.clear()
    b1 = TermSheet(
        bond_id="CACHE_1",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=0.07,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    b2 = b1.model_copy(update={"coupon_rate": 0.08})
    settle = date(2026, 12, 4)

    assert term_sheet_pricing_key(b1, settle) != term_sheet_pricing_key(b2, settle)
    _ = prepare_cashflow_batch([b1, b1, b2], settle, use_cache=True)
    assert SCHEDULE_CACHE.misses == 2
    assert SCHEDULE_CACHE.hits == 1

    expected_default = "numba" if NUMBA_AVAILABLE else "numpy"
    assert default_batch_backend_name() == expected_default
    assert resolve_backend(None, batch=True).name == expected_default
    assert resolve_backend(None, batch=False).name == "scalar"

    monkeypatch.setenv("BONDSMITH_BACKEND", "numpy")
    assert resolve_backend(None, batch=True).name == "numpy"
    assert price_bond(b1, settle, ytm=0.07).backend_used == "numpy"
    monkeypatch.delenv("BONDSMITH_BACKEND", raising=False)

    # Extreme YTM parity (deep discount + negative yield) on dirty_prices batch across backends
    zcb = TermSheet(
        bond_id="ZCB_EXT",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2034, 1, 15),
        coupon_type=CouponType.ZERO,
        frequency=0,
        day_count="ACT/365F",
        business_day_convention="Unadjusted",
    )
    dirty_targets = [108.0, 25.0, 108.0]  # negative ytm on zcb2, deep discount high ytm on zcb1
    for bname in ("scalar", "numpy", "numba"):
        yr = price_batch([b1, zcb, zcb], settle, dirty_prices=dirty_targets, backend=bname)
        assert yr.ytms[1] > 0.15
        assert yr.ytms[2] < 0.0
        pr = price_batch([b1, zcb, zcb], settle, ytms=yr.ytms, backend=bname)
        assert pr.dirty_prices == pytest.approx(dirty_targets, abs=1e-10)

    with pytest.raises(ValidationError):
        price_batch([b1], settle, ytms=[0.07], clean_prices=[100.0])


def test_cli_backend_and_quick_bench_smoke(tmp_path: Path) -> None:
    """Verify --backend flag across price/yield/run CLI and quick benchmark execution."""
    repo_root = Path(__file__).resolve().parents[2]
    ts_path = repo_root / "data" / "sample" / "term_sheets" / "01_in_gsec_10y.yaml"
    runner = CliRunner()

    r1 = runner.invoke(
        app,
        ["price", str(ts_path), "--yield", "7.5", "--settle", "2026-12-04", "--backend", "numpy"],
    )
    assert r1.exit_code == 0

    r2 = runner.invoke(
        app,
        [
            "yield",
            str(ts_path),
            "--clean-price",
            "98.0",
            "--settle",
            "2026-12-04",
            "--backend",
            "numba",
        ],
    )
    assert r2.exit_code == 0

    r_bench = runner.invoke(
        app,
        [
            "bench",
            "--smoke",
            "--out-json",
            str(tmp_path / "q_bench.json"),
            "--out-md",
            str(tmp_path / "q_bench.md"),
        ],
    )
    assert r_bench.exit_code == 0
    assert (tmp_path / "q_bench.json").is_file()
    assert (tmp_path / "q_bench.md").is_file()


def test_numba_python_fallback_and_backend_error_guards(tmp_path: Path) -> None:
    """Execute @njit .py_func parity, backend error guards, and benchmark report helpers."""
    from bondsmith.benchmark import (
        _bench_bootstrap,
        _bench_ingestion,
        _profile_10x_scale,
        render_markdown_report,
    )

    as_of = DEFAULT_VALUATION_DATE
    b = TermSheet(
        bond_id="NB_PY",
        issue_date=date(2024, 1, 15),
        maturity_date=date(2030, 1, 15),
        coupon_rate=0.07,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )
    batch = prepare_cashflow_batch([b], [as_of], use_cache=False)

    # Pure-Python .py_func execution matches JIT
    if NUMBA_AVAILABLE and hasattr(numba_price_batch, "py_func"):
        c_arr = np.zeros(1, dtype=np.float64)
        d_arr = np.zeros(1, dtype=np.float64)
        m_arr = np.zeros(1, dtype=np.float64)
        md_arr = np.zeros(1, dtype=np.float64)
        cv_arr = np.zeros(1, dtype=np.float64)
        dv_arr = np.zeros(1, dtype=np.float64)
        el_arr = np.zeros(1, dtype=np.float64)
        y_arr = np.zeros(1, dtype=np.float64)
        it_arr = np.zeros(1, dtype=np.int32)
        br_arr = np.zeros(1, dtype=np.int8)
        ok_arr = np.zeros(1, dtype=np.int8)

        numba_price_batch.py_func(
            batch.times,
            batch.amounts,
            batch.lengths,
            batch.eff_freqs,
            batch.accrued,
            np.array([0.07]),
            c_arr,
            d_arr,
        )
        numba_risk_batch.py_func(
            batch.times,
            batch.amounts,
            batch.lengths,
            batch.eff_freqs,
            batch.accrued,
            np.array([0.07]),
            c_arr,
            d_arr,
            m_arr,
            md_arr,
            cv_arr,
            dv_arr,
            el_arr,
        )
        numba_ytm_batch.py_func(
            batch.times,
            batch.amounts,
            batch.lengths,
            batch.eff_freqs,
            np.array([d_arr[0]]),
            1e-12,
            50,
            y_arr,
            it_arr,
            br_arr,
            ok_arr,
        )
        assert ok_arr[0] == 1
        assert y_arr[0] == pytest.approx(0.07, abs=1e-11)

        # Force Brent fallback (max_newton_iter=0) and helper error guards
        numba_ytm_batch.py_func(
            batch.times,
            batch.amounts,
            batch.lengths,
            batch.eff_freqs,
            np.array([d_arr[0]]),
            1e-12,
            0,
            y_arr,
            it_arr,
            br_arr,
            ok_arr,
        )
        assert ok_arr[0] == 1 and br_arr[0] == 1
        assert _nb_dirty_row.py_func(
            batch.times, batch.amounts, 0, int(batch.lengths[0]), 0.07, 2.0
        ) == pytest.approx(d_arr[0])
        assert (
            _nb_dirty_safe_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), -5.0, 2.0
            )[0]
            is False
        )
        assert (
            _nb_dirty_and_deriv_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), 0.07, 2.0
            )[1]
            < 0.0
        )
        assert (
            _nb_brent_row.py_func(
                batch.times,
                batch.amounts,
                0,
                int(batch.lengths[0]),
                100.0,
                2.0,
                0.2,
                0.3,
                1e-12,
                50,
            )[0]
            is False
        )
        assert (
            _nb_dirty_safe_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), 0.07, 2.0
            )[0]
            is True
        )
        assert (
            _nb_brent_row.py_func(
                batch.times,
                batch.amounts,
                0,
                int(batch.lengths[0]),
                d_arr[0],
                2.0,
                0.01,
                0.15,
                1e-12,
                50,
            )[0]
            is True
        )
        assert (
            _nb_ytm_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), -5.0, 2.0, 1e-12, 50
            )[0]
            is False
        )
        assert (
            _nb_ytm_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), d_arr[0], 2.0, 1e-12, 50
            )[0]
            is True
        )
        assert (
            _nb_ytm_row.py_func(
                batch.times, batch.amounts, 0, int(batch.lengths[0]), d_arr[0], 2.0, 1e-12, 0
            )[3]
            == 1
        )

    # Backend validation & extreme YTM error paths
    with pytest.raises(ValidationError):
        prepare_cashflow_batch([b], [as_of, as_of])
    for bname in ("scalar", "numpy", "numba"):
        bk = resolve_backend(bname, batch=True)
        with pytest.raises(ValidationError):
            bk.price_single(b, as_of)
        with pytest.raises(ConvergenceError):
            bk.price_batch([b], as_of, dirty_prices=[-10.0])

    # Exercise benchmark ingestion/bootstrap/markdown renderer quickly on 50 rows
    ing = _bench_ingestion([b] * 5, repeats=1, n_rows=20)
    assert ing["csv"]["rows_per_sec_median"] > 0.0
    boot = _bench_bootstrap(sample_par_curve_points(default_gsec_nss(as_of)), repeats=1)
    assert "monotone_convex" in boot
    prof10 = _profile_10x_scale([b] * 10, [0.07] * 10, as_of, max_n=100)
    assert "cprofile_top" in prof10
    md = render_markdown_report(
        {
            "mode": "quick",
            "repeats": 1,
            "environment": {
                "cpu_model": "test",
                "cpu_cores": 1,
                "python_version": "3.11",
                "numpy_version": "2.4",
                "numba_version": "0.68",
                "in_docker": False,
                "default_batch_backend": "numba",
            },
            "numba_cold_compile_sec": 1.0,
            "throughput": {
                "1000": {
                    "price": {
                        "scalar": {
                            "bonds_per_sec_median": 1000.0,
                            "bonds_per_sec_min": 900.0,
                            "bonds_per_sec_max": 1100.0,
                            "median_sec": 1.0,
                            "speedup_vs_scalar": 1.0,
                        }
                    }
                }
            },
            "single_bond_latency_us": {
                "scalar": {"reps": 10.0, "p50_us": 1.0, "p95_us": 2.0, "p99_us": 3.0}
            },
            "ytm_solver_telemetry": {
                "numba": {
                    "iterations_mean": 4.0,
                    "iterations_max": 6,
                    "brent_fallback_count": 0,
                    "brent_fallback_rate": 0.0,
                }
            },
            "peak_memory_mb": {"batch_10000": 10.0},
            "ingestion": ing,
            "bootstrap": boot,
            "scale_10x_analysis": prof10,
        }
    )
    assert "Bondsmith Performance Benchmarks" in md
    _ = tmp_path


def test_fast_regular_schedule_matches_full_generate_schedule() -> None:
    """Verify _try_fast_regular_schedule is bit-identical (< 1e-13) to full generate_schedule."""
    from bondsmith.pricing.scalar import (
        _try_fast_regular_schedule,
        extract_remaining_cashflows_and_times,
    )
    from bondsmith.schedule import generate_schedule

    settle = date(2026, 12, 4)
    for dcc in ("30/360_US", "30E/360", "ACT/365F", "ACT/360"):
        for freq in (1, 2, 4, 12):
            bond = TermSheet(
                bond_id=f"FAST_{dcc}_{freq}",
                face_value=100.0,
                issue_date=date(2024, 3, 15),
                maturity_date=date(2032, 3, 15),
                coupon_rate=0.0725,
                frequency=freq,
                day_count=dcc,
                business_day_convention="Unadjusted",
                calendar="WeekendsOnly",
            )
            fast = _try_fast_regular_schedule(bond, settle)
            assert fast is not None
            t_fast, a_fast, acc_fast = fast
            full_sched = generate_schedule(bond, settlement_date=settle)
            t_ref, a_ref, acc_ref = extract_remaining_cashflows_and_times(
                bond, settle, schedule=full_sched
            )
            assert len(t_fast) == len(t_ref)
            assert abs(acc_fast - acc_ref) < 1e-13
            assert max(abs(x - y) for x, y in zip(t_fast, t_ref, strict=True)) < 1e-13
            assert max(abs(x - y) for x, y in zip(a_fast, a_ref, strict=True)) < 1e-12


def test_smoke_benchmark_and_full_report_rendering(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise run_smoke_benchmark, full report rendering, and CLI quick-bench formatting."""
    import bondsmith.benchmark as bmod

    smoke_json = tmp_path / "smoke.json"
    smoke_md = tmp_path / "smoke.md"
    srep = bmod.run_smoke_benchmark(n_bonds=200, out_json=smoke_json, out_md=smoke_md)
    assert srep["n_bonds"] == 200
    assert srep["cold_e2e"]["bonds_per_sec"] > 0.0
    assert smoke_json.is_file() and smoke_md.is_file()

    fake_cell = {
        "bonds_per_sec_median": 5000.0,
        "bonds_per_sec_min": 4500.0,
        "bonds_per_sec_max": 5500.0,
        "median_sec": 0.2,
        "min_sec": 0.18,
        "max_sec": 0.22,
        "speedup_vs_scalar": 1.0,
    }
    fake_report = {
        "mode": "quick",
        "repeats": 1,
        "environment": {
            "environment_label": "Unit Test Host",
            "cpu_model": "test",
            "cpu_cores": 2,
            "python_version": "3.11",
            "numpy_version": "2.4",
            "numba_version": "0.68",
            "in_docker": False,
            "default_batch_backend": "numba",
        },
        "numba_cold_compile_sec": 1.0,
        "end_to_end_cold": {
            "heterogeneous": {"1000": {"scalar": fake_cell}},
            "regular_fastpath": {"100000": {"numba": fake_cell}},
        },
        "file_pipeline_100k_csv": {
            "rows": 100_000,
            "backend": "numba",
            "ingest": {"rows_per_sec_median": 10_000.0, "median_sec": 10.0},
            "cold_schedule_plus_risk": {"bonds_per_sec_median": 20_000.0, "median_sec": 5.0},
            "total_pipeline": {
                "bonds_per_sec_median": 6_666.0,
                "bonds_per_sec_min": 6_000.0,
                "bonds_per_sec_max": 7_000.0,
                "median_sec": 15.0,
                "ingest_share_pct": 66.7,
            },
        },
        "throughput": {"1000": {"price": {"scalar": fake_cell}}},
        "single_bond_latency_us": {
            "scalar": {"reps": 10.0, "p50_us": 1.0, "p95_us": 2.0, "p99_us": 3.0}
        },
        "ytm_solver_telemetry": {},
        "peak_memory_mb": {},
        "ingestion": {},
        "bootstrap": {},
        "scale_10x_analysis": {},
    }
    md = bmod.render_markdown_report(fake_report)
    assert "Headline End-to-End Throughput" in md
    assert "Full File-to-Price Pipeline" in md

    monkeypatch.setattr(bmod, "run_benchmark_suite", lambda **_: fake_report)
    res = CliRunner().invoke(app, ["bench", "--quick"])
    assert res.exit_code == 0
    assert "Bondsmith End-to-End Cold Summary" in res.stdout
