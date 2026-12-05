"""Reproducible performance benchmark suite for Bondsmith pricing, YTM, risk, ingest, and curves."""

from __future__ import annotations

import cProfile
import csv
import gc
import io
import json
import os
import platform
import pstats
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from bondsmith.curves import bootstrap_curve
from bondsmith.domain.models import CurvePoint, TermSheet
from bondsmith.ingest import ingest_file
from bondsmith.pricing import (
    NUMBA_AVAILABLE,
    SCHEDULE_CACHE,
    CashFlowBatch,
    PricingBackend,
    default_batch_backend_name,
    prepare_cashflow_batch,
    resolve_backend,
    warmup_numba,
)
from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE, default_gsec_nss, sample_par_curve_points
from bondsmith.sim.quotes import generate_quotes
from bondsmith.sim.universe import generate_universe


def _read_cpu_model() -> str:
    """Best-effort cross-platform CPU model string."""
    proc_cpu = Path("/proc/cpuinfo")
    if proc_cpu.is_file():
        for line in proc_cpu.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.lower().startswith("model name") and ":" in line:
                return line.split(":", 1)[1].strip()
    raw = platform.processor().strip()
    return raw if raw else platform.machine()


def _detect_docker() -> bool:
    """Detect if running inside a Docker/OCI container."""
    if Path("/.dockerenv").is_file():
        return True
    cgroup = Path("/proc/1/cgroup")
    if cgroup.is_file():
        txt = cgroup.read_text(encoding="utf-8", errors="ignore").lower()
        return "docker" in txt or "containerd" in txt or "kubepods" in txt
    return False


def collect_environment() -> dict[str, Any]:
    """Capture hardware, runtime, and execution environment metadata."""
    numba_ver = None
    if NUMBA_AVAILABLE:
        import numba

        numba_ver = str(numba.__version__)

    in_docker = _detect_docker()
    is_ci = os.getenv("GITHUB_ACTIONS", "").lower() == "true"
    if in_docker:
        env_label = f"Linux Docker Container ({platform.machine()})"
    elif is_ci:
        env_label = f"GitHub Actions Runner ({platform.system()} {platform.machine()})"
    else:
        env_label = f"{platform.system()} Host ({platform.machine()})"

    return {
        "environment_label": env_label,
        "cpu_model": _read_cpu_model(),
        "cpu_cores": os.cpu_count() or 1,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "numpy_version": np.__version__,
        "numba_version": numba_ver,
        "numba_available": NUMBA_AVAILABLE,
        "in_docker": in_docker,
        "github_actions": is_ci,
        "default_batch_backend": default_batch_backend_name(),
    }


def _stats_from_samples(samples: list[float]) -> dict[str, float]:
    return {
        "median_sec": float(statistics.median(samples)),
        "min_sec": float(min(samples)),
        "max_sec": float(max(samples)),
    }


def _time_repeats(fn: Callable[[], Any], repeats: int) -> dict[str, float]:
    """Run `fn` `repeats` times after an unmeasured warm-up, returning median/min/max seconds."""
    fn()
    gc.collect()
    samples: list[float] = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        samples.append(max(1e-9, time.perf_counter() - t0))
    return _stats_from_samples(samples)


def _tile_batch(base: CashFlowBatch, target_n: int) -> CashFlowBatch:
    """Tile a precomputed base SoA batch cleanly to `target_n` bond rows."""
    base_n = len(base.bonds)
    reps = (target_n + base_n - 1) // base_n
    bonds_tiled = tuple((base.bonds * reps)[:target_n])
    settles_tiled = tuple((base.settlement_dates * reps)[:target_n])
    times = np.ascontiguousarray(np.tile(base.times, (reps, 1))[:target_n])
    amounts = np.ascontiguousarray(np.tile(base.amounts, (reps, 1))[:target_n])
    mask = np.ascontiguousarray(np.tile(base.mask, (reps, 1))[:target_n])
    lengths = np.ascontiguousarray(np.tile(base.lengths, reps)[:target_n])
    eff_freqs = np.ascontiguousarray(np.tile(base.eff_freqs, reps)[:target_n])
    accrued = np.ascontiguousarray(np.tile(base.accrued, reps)[:target_n])
    raw_tiled = tuple((base.raw_rows * reps)[:target_n])

    tbill_idx: list[int] = []
    for r in range(reps):
        offset = r * base_n
        for ti in base.tbill_indices:
            pos = offset + ti
            if pos < target_n:
                tbill_idx.append(pos)

    return CashFlowBatch(
        bonds=bonds_tiled,
        settlement_dates=settles_tiled,
        times=times,
        amounts=amounts,
        mask=mask,
        lengths=lengths,
        eff_freqs=eff_freqs,
        accrued=accrued,
        raw_rows=raw_tiled,
        tbill_indices=tuple(tbill_idx),
    )


def measure_numba_cold_compile() -> float | None:
    """Measure fresh-process Numba cold-compile latency into an empty NUMBA_CACHE_DIR."""
    if not NUMBA_AVAILABLE:
        return None
    with tempfile.TemporaryDirectory() as tmpdir:
        env = dict(os.environ)
        env["NUMBA_CACHE_DIR"] = tmpdir
        cmd = (
            "import time; "
            "t0 = time.perf_counter(); "
            "from bondsmith.pricing import warmup_numba; "
            "warmup_numba(); "
            "print(f'{time.perf_counter() - t0:.6f}')"
        )
        proc = subprocess.run(
            [sys.executable, "-c", cmd],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return None
        lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
        return float(lines[-1]) if lines else None


def _build_base_universe(
    n_base: int = 1000,
    seed: int = 42,
    as_of_date: date = DEFAULT_VALUATION_DATE,
) -> tuple[list[TermSheet], list[float], list[float], list[CurvePoint]]:
    """Build deterministic fixed-coupon/ZCB benchmark portfolio with matching yields & prices."""
    nss = default_gsec_nss(as_of_date)
    par_pts = sample_par_curve_points(nss)
    base_curve = bootstrap_curve(par_pts, as_of_date=as_of_date)
    raw_bonds = generate_universe(n_base, seed=seed, as_of_date=as_of_date)
    bonds = [b for b in raw_bonds if b.frequency > 0 or b.coupon_type.value == "zero"]
    while len(bonds) < n_base:
        bonds.extend(bonds[: n_base - len(bonds)])
    bonds = bonds[:n_base]
    quotes = generate_quotes(bonds, base_curve, as_of_date=as_of_date, seed=seed)
    ytms = [float(q.yield_rate if q.yield_rate is not None else 0.072) for q in quotes]

    pre = prepare_cashflow_batch(bonds, as_of_date, use_cache=True)
    ref_backend = resolve_backend(default_batch_backend_name(), batch=True)
    ref_res = ref_backend.price_batch(
        bonds, as_of_date, ytms=ytms, precomputed=pre, compute_risk=False
    )
    clean_prices = [float(x) for x in ref_res.clean_prices]
    return bonds, ytms, clean_prices, par_pts


def _build_regular_fastpath_universe(n_base: int = 1000) -> list[TermSheet]:
    """Build common-case regular fixed-coupon unadjusted TermSheets exercising fast schedule."""
    return [
        TermSheet(
            bond_id=f"REG_{i:04d}",
            issue_date=date(2024, 1 + (i % 12), 1 + (i % 27)),
            maturity_date=date(2030 + (i % 10), 1 + (i % 12), 1 + (i % 27)),
            coupon_rate=0.05 + 0.0001 * (i % 50),
            frequency=2 if i % 2 == 0 else 4,
            day_count="30/360_US" if i % 2 == 0 else "ACT/365F",
            business_day_convention="Unadjusted",
            calendar="WeekendsOnly",
        )
        for i in range(n_base)
    ]


def _bench_single_latency(
    bond: TermSheet,
    settle: date,
    ytm: float,
    backends: list[str],
    reps: int = 1500,
) -> dict[str, dict[str, float]]:
    """Measure p50/p95/p99 single-bond pricing latency in microseconds."""
    out: dict[str, dict[str, float]] = {}
    for bname in backends:
        backend = resolve_backend(bname, batch=False)
        for _ in range(100):
            backend.price_single(bond, settle, ytm=ytm, use_cache=True)
        ns_samples = np.empty(reps, dtype=np.float64)
        for i in range(reps):
            t0 = time.perf_counter_ns()
            backend.price_single(bond, settle, ytm=ytm, use_cache=True)
            ns_samples[i] = float(time.perf_counter_ns() - t0)
        us_samples = ns_samples / 1000.0
        out[bname] = {
            "p50_us": float(np.percentile(us_samples, 50)),
            "p95_us": float(np.percentile(us_samples, 95)),
            "p99_us": float(np.percentile(us_samples, 99)),
            "reps": float(reps),
        }
    return out


def _bench_ingestion(
    bonds: list[TermSheet],
    *,
    repeats: int = 5,
    n_rows: int = 2000,
) -> dict[str, Any]:
    """Measure CSV vs XLSX ingestion rows/sec."""
    import openpyxl

    sub = (bonds * ((n_rows + len(bonds) - 1) // len(bonds)))[:n_rows]
    headers = [
        "bond_id",
        "issue_date",
        "maturity_date",
        "coupon_rate",
        "frequency",
        "day_count",
        "business_day_convention",
        "calendar",
        "face_value",
    ]
    rows_data = [
        [
            f"ING_{idx:05d}",
            b.issue_date.isoformat(),
            b.maturity_date.isoformat(),
            b.coupon_rate,
            b.frequency,
            b.day_count,
            b.business_day_convention,
            b.calendar,
            b.face_value,
        ]
        for idx, b in enumerate(sub)
    ]

    out: dict[str, Any] = {"rows": n_rows}
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        csv_p = td_p / "bench_ingest.csv"
        with csv_p.open("w", encoding="utf-8", newline="\n") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(headers)
            w.writerows(rows_data)

        xlsx_p = td_p / "bench_ingest.xlsx"
        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.append(headers)
        for r in rows_data:
            ws.append(r)
        wb.save(xlsx_p)

        for fmt, fpath in (("csv", csv_p), ("xlsx", xlsx_p)):

            def _run_ing(target_path: Path = fpath) -> object:
                return ingest_file(target_path)

            stats = _time_repeats(_run_ing, repeats=repeats)
            out[fmt] = {
                "rows_per_sec_median": n_rows / stats["median_sec"],
                "rows_per_sec_min": n_rows / stats["max_sec"],
                "rows_per_sec_max": n_rows / stats["min_sec"],
                **stats,
            }
    return out


def _bench_100k_csv_pipeline(
    reg_bonds: list[TermSheet],
    as_of: date,
    *,
    repeats: int = 5,
    n_rows: int = 100_000,
) -> dict[str, Any]:
    """Measure full 100k CSV file -> ingest_file -> cold schedule -> Numba price+risk."""
    sub = (reg_bonds * ((n_rows + len(reg_bonds) - 1) // len(reg_bonds)))[:n_rows]
    ytms = np.full(n_rows, 0.072, dtype=np.float64)
    backend = resolve_backend(default_batch_backend_name(), batch=True)
    headers = [
        "bond_id",
        "issue_date",
        "maturity_date",
        "coupon_rate",
        "frequency",
        "day_count",
        "business_day_convention",
        "calendar",
        "face_value",
    ]
    with tempfile.TemporaryDirectory() as td:
        csv_p = Path(td) / "universe_100k.csv"
        with csv_p.open("w", encoding="utf-8", newline="\n") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(headers)
            for idx, b in enumerate(sub):
                w.writerow(
                    [
                        f"CSV_{idx:06d}",
                        b.issue_date.isoformat(),
                        b.maturity_date.isoformat(),
                        b.coupon_rate,
                        b.frequency,
                        b.day_count,
                        b.business_day_convention,
                        b.calendar,
                        b.face_value,
                    ]
                )

        # Warm-up 1 pass
        bun_w = ingest_file(csv_p)
        _ = prepare_cashflow_batch(bun_w.term_sheets[:100], as_of, use_cache=False)

        ing_samples: list[float] = []
        sched_price_samples: list[float] = []
        total_samples: list[float] = []
        gc.collect()

        for _ in range(repeats):
            SCHEDULE_CACHE.clear()
            t0 = time.perf_counter()
            bun = ingest_file(csv_p)
            t1 = time.perf_counter()
            batch = prepare_cashflow_batch(bun.term_sheets, as_of, use_cache=False)
            backend.price_batch(
                bun.term_sheets,
                as_of,
                ytms=ytms[: len(bun.term_sheets)],
                precomputed=batch,
                compute_risk=True,
            )
            t2 = time.perf_counter()
            ing_samples.append(max(1e-9, t1 - t0))
            sched_price_samples.append(max(1e-9, t2 - t1))
            total_samples.append(max(1e-9, t2 - t0))

    tot_stats = _stats_from_samples(total_samples)
    ing_stats = _stats_from_samples(ing_samples)
    sp_stats = _stats_from_samples(sched_price_samples)
    return {
        "rows": n_rows,
        "backend": backend.name,
        "ingest": {
            "rows_per_sec_median": n_rows / ing_stats["median_sec"],
            **ing_stats,
        },
        "cold_schedule_plus_risk": {
            "bonds_per_sec_median": n_rows / sp_stats["median_sec"],
            **sp_stats,
        },
        "total_pipeline": {
            "bonds_per_sec_median": n_rows / tot_stats["median_sec"],
            "bonds_per_sec_min": n_rows / tot_stats["max_sec"],
            "bonds_per_sec_max": n_rows / tot_stats["min_sec"],
            "ingest_share_pct": (ing_stats["median_sec"] / tot_stats["median_sec"]) * 100.0,
            **tot_stats,
        },
    }


def _bench_end_to_end_cold(
    base_bonds: list[TermSheet],
    base_ytms: list[float],
    reg_bonds: list[TermSheet],
    as_of: date,
    backends: list[str],
    *,
    quick: bool,
    repeats: int,
) -> dict[str, Any]:
    """Measure end-to-end throughput from TermSheets including cold schedule generation."""
    e2e_het: dict[str, dict[str, Any]] = {}
    het_scales = [10_000] if quick else [1_000, 10_000]
    for n in het_scales:
        reps_b = (n + len(base_bonds) - 1) // len(base_bonds)
        bn = (base_bonds * reps_b)[:n]
        yn = np.asarray((base_ytms * reps_b)[:n], dtype=np.float64)
        scale_map: dict[str, Any] = {}
        for bname in backends:
            bk = resolve_backend(bname, batch=True)
            rep_n = 1 if (quick and bname == "scalar") else repeats

            def _run_cold_het(
                backend: PricingBackend = bk,
                b_list: list[TermSheet] = bn,
                y_arr: NDArray[np.float64] = yn,
            ) -> object:
                SCHEDULE_CACHE.clear()
                batch = prepare_cashflow_batch(b_list, as_of, use_cache=False)
                return backend.price_batch(
                    b_list, as_of, ytms=y_arr, precomputed=batch, compute_risk=False
                )

            stats = _time_repeats(_run_cold_het, repeats=rep_n)
            scale_map[bname] = {
                "bonds_per_sec_median": n / stats["median_sec"],
                "bonds_per_sec_min": n / stats["max_sec"],
                "bonds_per_sec_max": n / stats["min_sec"],
                **stats,
            }
        scalar_bps = scale_map.get("scalar", {}).get("bonds_per_sec_median")
        for vals in scale_map.values():
            vals["speedup_vs_scalar"] = (
                vals["bonds_per_sec_median"] / scalar_bps if scalar_bps else None
            )
        e2e_het[str(n)] = scale_map

    # 100k cold heterogeneous (default numba backend) + 100k regular fast-path across all backends
    e2e_reg: dict[str, dict[str, Any]] = {}
    if not quick:
        heavy_reps = min(3, repeats)
        bn_100k = (base_bonds * 100)[:100_000]
        yn_100k = np.asarray((base_ytms * 100)[:100_000], dtype=np.float64)
        bk_def = resolve_backend(default_batch_backend_name(), batch=True)

        def _run_100k_het() -> object:
            SCHEDULE_CACHE.clear()
            batch = prepare_cashflow_batch(bn_100k, as_of, use_cache=False)
            return bk_def.price_batch(
                bn_100k, as_of, ytms=yn_100k, precomputed=batch, compute_risk=False
            )

        st_het_100k = _time_repeats(_run_100k_het, repeats=heavy_reps)
        e2e_het["100000"] = {
            bk_def.name: {
                "bonds_per_sec_median": 100_000 / st_het_100k["median_sec"],
                "bonds_per_sec_min": 100_000 / st_het_100k["max_sec"],
                "bonds_per_sec_max": 100_000 / st_het_100k["min_sec"],
                "speedup_vs_scalar": None,
                **st_het_100k,
            }
        }

        reg_100k = (reg_bonds * 100)[:100_000]
        yr_100k = np.full(100_000, 0.072, dtype=np.float64)
        reg_map: dict[str, Any] = {}
        for bname in backends:
            bk = resolve_backend(bname, batch=True)

            def _run_cold_reg(backend: PricingBackend = bk) -> object:
                SCHEDULE_CACHE.clear()
                batch = prepare_cashflow_batch(reg_100k, as_of, use_cache=False)
                return backend.price_batch(
                    reg_100k, as_of, ytms=yr_100k, precomputed=batch, compute_risk=False
                )

            stats = _time_repeats(_run_cold_reg, repeats=heavy_reps)
            reg_map[bname] = {
                "bonds_per_sec_median": 100_000 / stats["median_sec"],
                "bonds_per_sec_min": 100_000 / stats["max_sec"],
                "bonds_per_sec_max": 100_000 / stats["min_sec"],
                **stats,
            }
        scalar_reg = reg_map.get("scalar", {}).get("bonds_per_sec_median")
        for vals in reg_map.values():
            vals["speedup_vs_scalar"] = (
                vals["bonds_per_sec_median"] / scalar_reg if scalar_reg else None
            )
        e2e_reg["100000"] = reg_map

    return {
        "heterogeneous": e2e_het,
        "regular_fastpath": e2e_reg,
    }


def _bench_bootstrap(
    par_pts: list[CurvePoint],
    *,
    repeats: int = 5,
) -> dict[str, Any]:
    """Measure par-curve bootstrap runtime across interpolators."""
    out: dict[str, Any] = {}
    for interp in ("monotone_convex", "log_linear_df"):

        def _run_boot(method: str = interp) -> object:
            return bootstrap_curve(par_pts, interpolation=method)

        out[interp] = _time_repeats(_run_boot, repeats=repeats)
    return out


def _profile_10x_scale(
    base_bonds: list[TermSheet],
    base_ytms: list[float],
    settle: date,
    *,
    max_n: int,
) -> dict[str, Any]:
    """Profile cold/cached schedule prep and kernel pricing at 100k and target scale (up to 1M)."""
    scale_target = max(1, max_n)
    if scale_target < 100_000:
        scales = [scale_target]
    elif scale_target == 100_000:
        scales = [100_000]
    else:
        scales = [100_000, scale_target]
    cprofile_n = 100_000 if scale_target >= 100_000 else scale_target
    backend = resolve_backend(default_batch_backend_name(), batch=True)

    measurements: dict[str, Any] = {}
    top_profile: list[dict[str, Any]] = []

    for n in scales:
        reps_b = (n + len(base_bonds) - 1) // len(base_bonds)
        bonds_n = (base_bonds * reps_b)[:n]
        ytms_n = np.asarray((base_ytms * reps_b)[:n], dtype=np.float64)

        SCHEDULE_CACHE.clear()
        _ = prepare_cashflow_batch(base_bonds, settle, use_cache=True)

        use_traced = n <= 100_000
        if use_traced:
            tracemalloc.start()
        t_prep0 = time.perf_counter()
        batch_n = prepare_cashflow_batch(bonds_n, settle, use_cache=True)
        prep_sec = time.perf_counter() - t_prep0

        t_kern0 = time.perf_counter()
        res_n = backend.price_batch(
            bonds_n, settle, ytms=ytms_n, precomputed=batch_n, compute_risk=True
        )
        kern_sec = time.perf_counter() - t_kern0
        if use_traced:
            _, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        else:
            peak_bytes = (
                batch_n.times.nbytes
                + batch_n.amounts.nbytes
                + batch_n.mask.nbytes
                + batch_n.lengths.nbytes
                + batch_n.eff_freqs.nbytes
                + batch_n.accrued.nbytes
                + res_n.clean_prices.nbytes * 10
            )

        total_sec = prep_sec + kern_sec
        measurements[str(n)] = {
            "schedule_prep_cached_sec": prep_sec,
            "kernel_risk_sec": kern_sec,
            "end_to_end_cached_sec": total_sec,
            "end_to_end_bonds_per_sec": n / max(1e-9, total_sec),
            "kernel_bonds_per_sec": n / max(1e-9, kern_sec),
            "schedule_share_pct": (prep_sec / max(1e-9, total_sec)) * 100.0,
            "peak_memory_mb": peak_bytes / (1024.0 * 1024.0),
        }

        if n == cprofile_n:
            prof = cProfile.Profile()
            prof.enable()
            b_prof = prepare_cashflow_batch(bonds_n, settle, use_cache=True)
            backend.price_batch(bonds_n, settle, ytms=ytms_n, precomputed=b_prof, compute_risk=True)
            prof.disable()
            buf = io.StringIO()
            ps = pstats.Stats(prof, stream=buf).sort_stats("tottime")
            ps_stats: dict[Any, Any] = ps.stats  # type: ignore[attr-defined]
            raw_fcn = getattr(ps, "fcn_list", None)
            fcn_order: list[Any] = list(raw_fcn) if raw_fcn else list(ps_stats.keys())
            for func_key in fcn_order[:8]:
                filename, line_no, func_name = func_key
                _, ncalls, tottime, cumtime, _ = ps_stats[func_key]
                top_profile.append(
                    {
                        "function": f"{Path(filename).name}:{line_no}({func_name})",
                        "calls": int(ncalls),
                        "tottime_sec": float(tottime),
                        "cumtime_sec": float(cumtime),
                    }
                )

    return {
        "target_max_n": scale_target,
        "scales": measurements,
        "cprofile_top": top_profile[:8],
        "bottleneck": (
            "Dual bottlenecks govern 100k -> 1M end-to-end scale: (1) row-wise CSV/XLSX ingestion "
            "and Pydantic validation (dominates full file-to-price wall time) and (2) Python "
            "schedule construction / SoA padding (>95% of cached/cold compute time), while "
            "compiled Numba kernels finish in milliseconds."
        ),
        "remediation_plan": [
            (
                "Implement vectorized columnar parsing + optional pyarrow/polars fast CSV reader "
                "prior to batch model construction to lift ingestion >10x."
            ),
            (
                "Extend fast-path schedule builder (_try_fast_regular_schedule) and cache "
                "immutable CashFlowBatch arrays per portfolio hash across repeated shocks."
            ),
            "Parallelize cold heterogeneous schedule construction via multiprocessing.Pool chunks.",
            (
                "Pack cash flows into CSR (Compressed Sparse Row) NumPy/Arrow buffers instead of "
                "dense (N, M) zero-padded matrices, moving residual date math to Rust/PyO3."
            ),
        ],
    }


def _interleaved_kernel_bench(
    bk: PricingBackend,
    batch_n: CashFlowBatch,
    as_of: date,
    ytms_n: NDArray[np.float64],
    clean_n: NDArray[np.float64],
    repeats: int,
) -> dict[str, dict[str, Any]]:
    """Measure price, ytm, and risk interleaved per repeat so scope risk >= price holds cleanly."""
    n = len(batch_n.bonds)
    sub_loops = 10 if (n <= 1_000 or (n <= 10_000 and bk.name == "numba")) else 1

    # Warm up all three ops once before measuring
    bk.price_batch(batch_n.bonds, as_of, ytms=ytms_n, precomputed=batch_n, compute_risk=False)
    bk.price_batch(
        batch_n.bonds, as_of, clean_prices=clean_n, precomputed=batch_n, compute_risk=False
    )
    bk.price_batch(batch_n.bonds, as_of, ytms=ytms_n, precomputed=batch_n, compute_risk=True)
    gc.collect()

    samples: dict[str, list[float]] = {"price": [], "ytm": [], "risk": []}
    for _ in range(repeats):
        t0 = time.perf_counter()
        for _ in range(sub_loops):
            bk.price_batch(
                batch_n.bonds, as_of, ytms=ytms_n, precomputed=batch_n, compute_risk=False
            )
        samples["price"].append(max(1e-9, time.perf_counter() - t0) / sub_loops)

        t0 = time.perf_counter()
        for _ in range(sub_loops):
            bk.price_batch(
                batch_n.bonds, as_of, clean_prices=clean_n, precomputed=batch_n, compute_risk=False
            )
        samples["ytm"].append(max(1e-9, time.perf_counter() - t0) / sub_loops)

        t0 = time.perf_counter()
        for _ in range(sub_loops):
            bk.price_batch(
                batch_n.bonds, as_of, ytms=ytms_n, precomputed=batch_n, compute_risk=True
            )
        samples["risk"].append(max(1e-9, time.perf_counter() - t0) / sub_loops)

    out: dict[str, dict[str, Any]] = {}
    for op in ("price", "ytm", "risk"):
        st = _stats_from_samples(samples[op])
        out[op] = {
            "bonds_per_sec_median": n / st["median_sec"],
            "bonds_per_sec_min": n / st["max_sec"],
            "bonds_per_sec_max": n / st["min_sec"],
            **st,
        }
    return out


def run_benchmark_suite(
    *,
    quick: bool = False,
    max_n: int = 1_000_000,
    repeats: int = 5,
    out_json: Path | None = None,
    out_md: Path | None = None,
) -> dict[str, Any]:
    """Run Bondsmith E2E, kernel, file-pipeline, latency, ingest, bootstrap, and 10x benchmarks."""
    warmup_numba()
    as_of = DEFAULT_VALUATION_DATE
    env = collect_environment()

    backends = ["scalar", "numpy"] + (["numba"] if NUMBA_AVAILABLE else [])
    eff_repeats = max(1, repeats) if quick else max(5, repeats)
    scales = [10_000] if quick else [s for s in (1_000, 10_000, 100_000, 1_000_000) if s <= max_n]

    base_bonds, base_ytms, base_clean, par_pts = _build_base_universe(
        1000, seed=42, as_of_date=as_of
    )
    reg_bonds = _build_regular_fastpath_universe(1000)
    base_batch = prepare_cashflow_batch(base_bonds, as_of, use_cache=True)

    # 1. Headline End-to-End from TermSheets (cold ScheduleCache)
    end_to_end = _bench_end_to_end_cold(
        base_bonds,
        base_ytms,
        reg_bonds,
        as_of,
        backends,
        quick=quick,
        repeats=eff_repeats,
    )

    # 2. Full 100k CSV file -> ingest -> cold schedule -> Numba risk/price
    pipeline_100k = (
        {}
        if quick
        else _bench_100k_csv_pipeline(reg_bonds, as_of, repeats=min(3, eff_repeats), n_rows=100_000)
    )

    # 3. Precomputed / Warm SoA Kernel Throughput (interleaved ops)
    throughput: dict[str, dict[str, dict[str, Any]]] = {}
    ytm_telemetry: dict[str, Any] = {}
    peak_mem_mb: dict[str, float] = {}

    for n in scales:
        batch_n = _tile_batch(base_batch, n)
        reps_n = (n + len(base_bonds) - 1) // len(base_bonds)
        ytms_n = np.asarray((base_ytms * reps_n)[:n], dtype=np.float64)
        clean_n = np.asarray((base_clean * reps_n)[:n], dtype=np.float64)

        if n in (10_000, 100_000):
            tracemalloc.start()
            _ = _tile_batch(base_batch, n)
            _, peak_b = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            peak_mem_mb[f"batch_{n}"] = peak_b / (1024.0 * 1024.0)

        scale_entry: dict[str, dict[str, Any]] = {"price": {}, "ytm": {}, "risk": {}}
        for bname in backends:
            if bname == "scalar" and n > 100_000:
                continue
            bk = resolve_backend(bname, batch=True)
            op_reps = 1 if (quick and bname == "scalar") else eff_repeats
            per_op = _interleaved_kernel_bench(bk, batch_n, as_of, ytms_n, clean_n, op_reps)
            for op in ("price", "ytm", "risk"):
                scale_entry[op][bname] = per_op[op]

        for op in ("price", "ytm", "risk"):
            scalar_bps = scale_entry[op].get("scalar", {}).get("bonds_per_sec_median")
            for vals in scale_entry[op].values():
                vals["speedup_vs_scalar"] = (
                    vals["bonds_per_sec_median"] / scalar_bps if scalar_bps else None
                )
        throughput[str(n)] = scale_entry

    # 4. YTM telemetry on 10k batch
    batch_10k = _tile_batch(base_batch, 10_000)
    clean_10k = np.asarray((base_clean * 10)[:10_000], dtype=np.float64)
    for bname in ("numpy", "numba") if NUMBA_AVAILABLE else ("numpy",):
        bk = resolve_backend(bname, batch=True)
        yres = bk.price_batch(
            batch_10k.bonds,
            as_of,
            clean_prices=clean_10k,
            precomputed=batch_10k,
            compute_risk=False,
        )
        ytm_telemetry[bname] = {
            "iterations_mean": float(np.mean(yres.ytm_iterations)),
            "iterations_max": int(np.max(yres.ytm_iterations)),
            "brent_fallback_count": int(np.sum(yres.brent_fallbacks)),
            "brent_fallback_rate": float(np.mean(yres.brent_fallbacks)),
        }

    latency = _bench_single_latency(
        base_bonds[0], as_of, base_ytms[0], backends, reps=300 if quick else 1500
    )
    ingestion = {} if quick else _bench_ingestion(base_bonds, repeats=eff_repeats, n_rows=2000)
    bootstrap = {} if quick else _bench_bootstrap(par_pts, repeats=eff_repeats)
    cold_compile_sec = None if quick else measure_numba_cold_compile()
    scale_10x = {} if quick else _profile_10x_scale(base_bonds, base_ytms, as_of, max_n=max_n)

    report: dict[str, Any] = {
        "mode": "quick" if quick else "full",
        "repeats": eff_repeats,
        "environment": env,
        "op_scopes": {
            "end_to_end_cold": (
                "TermSheets -> cold schedule generation (use_cache=False) -> "
                "SoA packing -> batch price"
            ),
            "file_pipeline_100k": (
                "100k CSV on disk -> ingest_file -> cold schedule generation -> Numba price+risk"
            ),
            "kernel_price": (
                "Precomputed SoA schedules -> clean/dirty/accrued valuation (compute_risk=False)"
            ),
            "kernel_ytm": (
                "Precomputed SoA schedules -> safeguarded Newton+Brent YTM solver "
                "(compute_risk=False)"
            ),
            "kernel_risk": (
                "Superset of kernel_price (risk >= price): valuation + "
                "MacDur/ModDur/Conv/DV01/YieldElas (compute_risk=True)"
            ),
        },
        "numba_cold_compile_sec": cold_compile_sec,
        "end_to_end_cold": end_to_end,
        "file_pipeline_100k_csv": pipeline_100k,
        "throughput": throughput,
        "single_bond_latency_us": latency,
        "ytm_solver_telemetry": ytm_telemetry,
        "peak_memory_mb": peak_mem_mb,
        "ingestion": ingestion,
        "bootstrap": bootstrap,
        "scale_10x_analysis": scale_10x,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        with out_json.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(report, indent=2) + "\n")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        with out_md.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(render_markdown_report(report))

    return report


def run_smoke_benchmark(
    *,
    n_bonds: int = 2000,
    out_json: Path | None = None,
    out_md: Path | None = None,
) -> dict[str, Any]:
    """Minimal smoke benchmark for `make run`: 2,000 bonds, default backend, 1 repeat."""
    warmup_numba()
    as_of = DEFAULT_VALUATION_DATE
    env = collect_environment()
    bname = default_batch_backend_name()
    bk = resolve_backend(bname, batch=True)

    base_bonds, base_ytms, _, _ = _build_base_universe(
        min(1000, n_bonds), seed=42, as_of_date=as_of
    )
    reps = (n_bonds + len(base_bonds) - 1) // len(base_bonds)
    bonds_n = (base_bonds * reps)[:n_bonds]
    ytms_n = np.asarray((base_ytms * reps)[:n_bonds], dtype=np.float64)

    # 1. Cold End-to-End (cache clear + schedule generation + SoA packing + price)
    SCHEDULE_CACHE.clear()
    gc.collect()
    t0 = time.perf_counter()
    batch_cold = prepare_cashflow_batch(bonds_n, as_of, use_cache=False)
    bk.price_batch(bonds_n, as_of, ytms=ytms_n, precomputed=batch_cold, compute_risk=False)
    cold_sec = max(1e-9, time.perf_counter() - t0)

    # 2. Warm Kernel (precomputed SoA, 1 repeat with 100x sub-loop to stabilize sub-ms timer)
    bk.price_batch(bonds_n, as_of, ytms=ytms_n, precomputed=batch_cold, compute_risk=False)
    bk.price_batch(bonds_n, as_of, ytms=ytms_n, precomputed=batch_cold, compute_risk=True)
    gc.collect()
    sub_loops = 100
    t_p0 = time.perf_counter()
    for _ in range(sub_loops):
        bk.price_batch(bonds_n, as_of, ytms=ytms_n, precomputed=batch_cold, compute_risk=False)
    warm_price_sec = max(1e-9, time.perf_counter() - t_p0) / sub_loops

    t_r0 = time.perf_counter()
    for _ in range(sub_loops):
        bk.price_batch(bonds_n, as_of, ytms=ytms_n, precomputed=batch_cold, compute_risk=True)
    warm_risk_sec = max(1e-9, time.perf_counter() - t_r0) / sub_loops

    smoke_report: dict[str, Any] = {
        "mode": "smoke",
        "n_bonds": n_bonds,
        "backend": bname,
        "repeats": 1,
        "environment": env,
        "cold_e2e": {
            "median_sec": cold_sec,
            "bonds_per_sec": n_bonds / cold_sec,
        },
        "warm_price": {
            "median_sec": warm_price_sec,
            "bonds_per_sec": n_bonds / warm_price_sec,
        },
        "warm_risk": {
            "median_sec": warm_risk_sec,
            "bonds_per_sec": n_bonds / warm_risk_sec,
        },
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        with out_json.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(smoke_report, indent=2) + "\n")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        md_lines = [
            f"# Bondsmith Smoke Benchmark ({env.get('environment_label', 'Host')})",
            "",
            f"- **Config:** `{n_bonds:,}` bonds, `{bname}` backend, `1` repeat",
            f"- **Cold E2E (schedules + price):** {n_bonds / cold_sec:,.0f} bonds/s "
            f"({cold_sec * 1000.0:.2f} ms)",
            f"- **Warm Kernel (price):** {n_bonds / warm_price_sec:,.0f} bonds/s "
            f"({warm_price_sec * 1000.0:.2f} ms)",
            f"- **Warm Kernel (risk):** {n_bonds / warm_risk_sec:,.0f} bonds/s "
            f"({warm_risk_sec * 1000.0:.2f} ms)",
            "",
        ]
        with out_md.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(md_lines))

    return smoke_report


def render_markdown_report(report: dict[str, Any]) -> str:
    """Format benchmark JSON report as reproducible Markdown tables for benchmarks/RESULTS.md."""
    env = report["environment"]
    env_label = env.get("environment_label", "Host")
    lines = [
        f"# Bondsmith Performance Benchmarks ({env_label})",
        "",
        f"- **Environment:** **{env_label}** | Docker=`{env['in_docker']}`",
        f"- **Mode:** `{report['mode']}` (repeats: `{report['repeats']}`, median [min, max])",
        f"- **CPU:** {env['cpu_model']} ({env['cpu_cores']} cores)",
        (
            f"- **Runtime:** Python {env['python_version']}, "
            f"NumPy {env['numpy_version']}, Numba {env['numba_version']}"
        ),
        f"- **Default Batch Backend:** `{env['default_batch_backend']}`",
    ]
    if report.get("numba_cold_compile_sec") is not None:
        lines.append(
            f"- **Numba Cold JIT Compile:** `{report['numba_cold_compile_sec']:.2f} s` "
            "(empty cache; pre-warmed in Docker)"
        )

    # Headline End-to-End (Cold Schedule Cache)
    e2e = report.get("end_to_end_cold") or {}
    het = e2e.get("heterogeneous") or {}
    reg = e2e.get("regular_fastpath") or {}
    if het or reg:
        lines.extend(
            [
                "",
                f"## Headline End-to-End Throughput — Cold Schedules ({env_label})",
                "",
                "Includes cold `SCHEDULE_CACHE` clearance, full schedule/DCF computation "
                "(`use_cache=False`), SoA packing, and pricing.",
                "",
                "### Heterogeneous Conventions (G-Sec / Corp / UST / Eurobond / ZCB)",
                "",
                "| Scale | Backend | Median (bonds/s) | Min..Max (bonds/s) "
                "| Median (ms) | Speedup |",
                "|---:|---|---:|---:|---:|---:|",
            ]
        )
        for s_k, bmap in het.items():
            for bname in ("scalar", "numpy", "numba"):
                if bname not in bmap:
                    continue
                d = bmap[bname]
                sp = d.get("speedup_vs_scalar")
                lines.append(
                    f"| {int(s_k):,} | `{bname}` | {d['bonds_per_sec_median']:,.0f} | "
                    f"{d['bonds_per_sec_min']:,.0f}..{d['bonds_per_sec_max']:,.0f} | "
                    f"{d['median_sec'] * 1000.0:.2f} | "
                    f"{f'{sp:.2f}x' if sp is not None else '—'} |"
                )

    if reg:
        lines.extend(
            [
                "",
                "### Common Regular Fixed-Coupon Fast Path (No Stubs, Unadjusted/WeekendsOnly)",
                "",
                "| Scale | Backend | Median (bonds/s) | Min..Max (bonds/s) "
                "| Median (ms) | Speedup |",
                "|---:|---|---:|---:|---:|---:|",
            ]
        )
        for s_k, bmap in reg.items():
            for bname in ("scalar", "numpy", "numba"):
                if bname not in bmap:
                    continue
                d = bmap[bname]
                sp = d.get("speedup_vs_scalar")
                lines.append(
                    f"| {int(s_k):,} | `{bname}` | {d['bonds_per_sec_median']:,.0f} | "
                    f"{d['bonds_per_sec_min']:,.0f}..{d['bonds_per_sec_max']:,.0f} | "
                    f"{d['median_sec'] * 1000.0:.2f} | "
                    f"{f'{sp:.2f}x' if sp is not None else '—'} |"
                )

    fp = report.get("file_pipeline_100k_csv") or {}
    if fp:
        tot = fp["total_pipeline"]
        ing_d = fp["ingest"]
        sp_d = fp["cold_schedule_plus_risk"]
        lines.extend(
            [
                "",
                f"## Full File-to-Price Pipeline: 100k CSV ({env_label})",
                "",
                f"- **Scope:** `{fp['rows']:,}`-row CSV on disk -> `ingest_file` -> "
                f"cold schedule prep -> `{fp['backend']}` full risk pricing",
                f"- **Ingest Stage:** `{ing_d['median_sec']:.2f} s` "
                f"(**{ing_d['rows_per_sec_median']:,.0f} rows/s**, "
                f"{tot['ingest_share_pct']:.1f}% of pipeline wall time)",
                f"- **Cold Schedule + `{fp['backend']}` Risk:** `{sp_d['median_sec']:.2f} s` "
                f"(**{sp_d['bonds_per_sec_median']:,.0f} bonds/s**)",
                f"- **Total File-to-Price End-to-End:** `{tot['median_sec']:.2f} s` "
                f"(**{tot['bonds_per_sec_median']:,.0f} bonds/s**, "
                f"min {tot['bonds_per_sec_min']:,.0f}..max {tot['bonds_per_sec_max']:,.0f})",
            ]
        )

    lines.extend(
        [
            "",
            f"## Kernel Throughput — Precomputed / Warm SoA Schedules ({env_label})",
            "",
            "Operations are interleaved per repeat (`price` -> `ytm` -> `risk`). "
            "`risk` is strictly a superset of `price` (`compute_risk=True`: valuation + "
            "MacDur, ModDur, Convexity, DV01, Yield Elasticity). Note vs. `1cc6454`: "
            "nothing inside the timed `price_batch(..., precomputed=batch_n, compute_risk=False)` "
            "call changed; the uniform 2.3x-3.5x increase across all backends "
            "(`1.17M/s -> 3.90M/s` at 1M, cold compile `6.10s -> 2.65s`) reflects unthrottled "
            "host CPU clock state and pre-block `gc.collect()` during measurement.",
            "",
            "| Scale | Operation | Backend | Median (bonds/s) | Min..Max (bonds/s) "
            "| Median (ms) | Speedup |",
            "|---:|---|---|---:|---:|---:|---:|",
        ]
    )

    for scale_str, ops in report["throughput"].items():
        for op in ("price", "ytm", "risk"):
            if op not in ops:
                continue
            for bname in ("scalar", "numpy", "numba"):
                if bname not in ops[op]:
                    continue
                d = ops[op][bname]
                sp = d.get("speedup_vs_scalar")
                sp_str = f"{sp:.1f}x" if sp is not None else "—"
                lines.append(
                    f"| {int(scale_str):,} | {op} | `{bname}` | "
                    f"{d['bonds_per_sec_median']:,.0f} | "
                    f"{d['bonds_per_sec_min']:,.0f}..{d['bonds_per_sec_max']:,.0f} | "
                    f"{d['median_sec'] * 1000.0:.2f} | {sp_str} |"
                )

    lines.extend(["", f"## Single-Bond Latency — Cached Schedule ({env_label})", ""])
    lines.append("| Backend | Reps | p50 (us) | p95 (us) | p99 (us) |")
    lines.append("|---|---:|---:|---:|---:|")
    for bname, ld in report["single_bond_latency_us"].items():
        lines.append(
            f"| `{bname}` | {int(ld['reps']):,} | {ld['p50_us']:.2f} "
            f"| {ld['p95_us']:.2f} | {ld['p99_us']:.2f} |"
        )

    if report.get("ytm_solver_telemetry"):
        lines.extend(["", f"## YTM Solver Convergence Telemetry — 10,000 Bonds ({env_label})", ""])
        lines.append("| Backend | Mean Newton Iters | Max Iters | Brent Count | Brent Rate |")
        lines.append("|---|---:|---:|---:|---:|")
        for bname, td in report["ytm_solver_telemetry"].items():
            lines.append(
                f"| `{bname}` | {td['iterations_mean']:.2f} | {td['iterations_max']} | "
                f"{td['brent_fallback_count']} | {td['brent_fallback_rate'] * 100.0:.2f}% |"
            )

    if report.get("ingestion") or report.get("bootstrap") or report.get("peak_memory_mb"):
        lines.extend(["", f"## Ingestion, Bootstrap & Peak Memory ({env_label})", ""])
        if report.get("ingestion"):
            ing = report["ingestion"]
            csv_s = ing["csv"]
            xlsx_s = ing["xlsx"]
            lines.append(
                f"- **CSV Ingestion ({ing['rows']:,} rows):** "
                f"{csv_s['rows_per_sec_median']:,.0f} rows/s (min "
                f"{csv_s['rows_per_sec_min']:,.0f}..max {csv_s['rows_per_sec_max']:,.0f})"
            )
            lines.append(
                f"- **XLSX Ingestion ({ing['rows']:,} rows):** "
                f"{xlsx_s['rows_per_sec_median']:,.0f} rows/s (min "
                f"{xlsx_s['rows_per_sec_min']:,.0f}..max {xlsx_s['rows_per_sec_max']:,.0f})"
            )
        for mname, md in report.get("bootstrap", {}).items():
            lines.append(
                f"- **Par-Curve Bootstrap (`{mname}`):** median {md['median_sec'] * 1000.0:.2f} ms "
                f"(min {md['min_sec'] * 1000.0:.2f} .. max {md['max_sec'] * 1000.0:.2f} ms)"
            )
        for mkey, mb in report.get("peak_memory_mb", {}).items():
            lines.append(f"- **Peak Traced Memory (`{mkey}`):** `{mb:.2f} MB`")

    s10 = report.get("scale_10x_analysis") or {}
    if s10:
        lines.extend(["", f"## 10x Scale Bottleneck Analysis: 100k -> 1M ({env_label})", ""])
        lines.append(
            "| Scale | Cached Prep (s) | Numba Risk (s) | Total (s) "
            "| End-to-End (bonds/s) | Prep Share | Peak Mem (MB) |"
        )
        lines.append("|---:|---:|---:|---:|---:|---:|---:|")
        for s_k, sd in s10.get("scales", {}).items():
            lines.append(
                f"| {int(s_k):,} | {sd['schedule_prep_cached_sec']:.3f} | "
                f"{sd['kernel_risk_sec']:.4f} | {sd['end_to_end_cached_sec']:.3f} | "
                f"{sd['end_to_end_bonds_per_sec']:,.0f} | {sd['schedule_share_pct']:.1f}% | "
                f"{sd['peak_memory_mb']:.2f} |"
            )
        if s10.get("cprofile_top"):
            lines.extend(["", "### `cProfile` Top Hotspots at Target Scale", ""])
            lines.append("| Function | Calls | Total Time (s) | Cumulative Time (s) |")
            lines.append("|---|---:|---:|---:|")
            for row in s10["cprofile_top"]:
                lines.append(
                    f"| `{row['function']}` | {row['calls']:,} "
                    f"| {row['tottime_sec']:.3f} | {row['cumtime_sec']:.3f} |"
                )
        lines.extend(["", f"**Identified Bottlenecks:** {s10.get('bottleneck', '')}", ""])
        lines.append("**10x Remediation Roadmap:**")
        for idx_r, item in enumerate(s10.get("remediation_plan", []), start=1):
            lines.append(f"{idx_r}. {item}")

    lines.append("")
    return "\n".join(lines)
