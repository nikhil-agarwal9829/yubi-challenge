# Bondsmith Performance Benchmarks (Windows Host (AMD64))

- **Environment:** **Windows Host (AMD64)** | Docker=`False`
- **Mode:** `full` (repeats: `5`, median [min, max])
- **CPU:** Intel64 Family 6 Model 183 Stepping 1, GenuineIntel (16 cores)
- **Runtime:** Python 3.11.6, NumPy 2.4.6, Numba 0.68.1
- **Default Batch Backend:** `numba`
- **Numba Cold JIT Compile:** `2.65 s` (empty cache; pre-warmed in Docker)

## Headline End-to-End Throughput — Cold Schedules (Windows Host (AMD64))

Includes cold `SCHEDULE_CACHE` clearance, full schedule/DCF computation (`use_cache=False`), SoA packing, and pricing.

### Heterogeneous Conventions (G-Sec / Corp / UST / Eurobond / ZCB)

| Scale | Backend | Median (bonds/s) | Min..Max (bonds/s) | Median (ms) | Speedup |
|---:|---|---:|---:|---:|---:|
| 1,000 | `scalar` | 2,826 | 2,663..3,323 | 353.81 | 1.00x |
| 1,000 | `numpy` | 2,850 | 1,918..3,507 | 350.85 | 1.01x |
| 1,000 | `numba` | 2,776 | 2,661..3,307 | 360.22 | 0.98x |
| 10,000 | `scalar` | 2,380 | 2,241..2,975 | 4200.82 | 1.00x |
| 10,000 | `numpy` | 2,612 | 2,371..2,812 | 3828.90 | 1.10x |
| 10,000 | `numba` | 2,759 | 2,640..3,022 | 3624.86 | 1.16x |
| 100,000 | `numba` | 6,006 | 2,591..8,093 | 16649.46 | — |

### Common Regular Fixed-Coupon Fast Path (No Stubs, Unadjusted/WeekendsOnly)

| Scale | Backend | Median (bonds/s) | Min..Max (bonds/s) | Median (ms) | Speedup |
|---:|---|---:|---:|---:|---:|
| 100,000 | `scalar` | 42,006 | 41,340..42,413 | 2380.60 | 1.00x |
| 100,000 | `numpy` | 45,500 | 45,429..45,932 | 2197.82 | 1.08x |
| 100,000 | `numba` | 46,872 | 46,442..47,067 | 2133.47 | 1.12x |

## Full File-to-Price Pipeline: 100k CSV (Windows Host (AMD64))

- **Scope:** `100,000`-row CSV on disk -> `ingest_file` -> cold schedule prep -> `numba` full risk pricing
- **Ingest Stage:** `5.08 s` (**19,701 rows/s**, 70.5% of pipeline wall time)
- **Cold Schedule + `numba` Risk:** `2.59 s` (**38,682 bonds/s**)
- **Total File-to-Price End-to-End:** `7.20 s` (**13,889 bonds/s**, min 13,045..max 14,051)

## Kernel Throughput — Precomputed / Warm SoA Schedules (Windows Host (AMD64))

Operations are interleaved per repeat (`price` -> `ytm` -> `risk`). `risk` is strictly a superset of `price` (`compute_risk=True`: valuation + MacDur, ModDur, Convexity, DV01, Yield Elasticity). Note vs. `1cc6454`: nothing inside the timed `price_batch(..., precomputed=batch_n, compute_risk=False)` call changed; the uniform 2.3x-3.5x increase across all backends (`1.17M/s -> 3.90M/s` at 1M, cold compile `6.10s -> 2.65s`) reflects unthrottled host CPU clock state and pre-block `gc.collect()` during measurement.

| Scale | Operation | Backend | Median (bonds/s) | Min..Max (bonds/s) | Median (ms) | Speedup |
|---:|---|---|---:|---:|---:|---:|
| 1,000 | price | `scalar` | 391,368 | 369,444..402,004 | 2.56 | 1.0x |
| 1,000 | price | `numpy` | 1,022,275 | 765,216..1,085,517 | 0.98 | 2.6x |
| 1,000 | price | `numba` | 4,547,315 | 3,337,338..4,608,083 | 0.22 | 11.6x |
| 1,000 | ytm | `scalar` | 51,084 | 50,434..52,118 | 19.58 | 1.0x |
| 1,000 | ytm | `numpy` | 108,704 | 107,175..115,082 | 9.20 | 2.1x |
| 1,000 | ytm | `numba` | 434,446 | 423,618..441,437 | 2.30 | 8.5x |
| 1,000 | risk | `scalar` | 161,599 | 159,363..164,782 | 6.19 | 1.0x |
| 1,000 | risk | `numpy` | 610,694 | 523,346..636,809 | 1.64 | 3.8x |
| 1,000 | risk | `numba` | 4,184,275 | 4,005,929..4,276,794 | 0.24 | 25.9x |
| 10,000 | price | `scalar` | 398,108 | 378,398..412,996 | 25.12 | 1.0x |
| 10,000 | price | `numpy` | 668,843 | 625,641..711,673 | 14.95 | 1.7x |
| 10,000 | price | `numba` | 4,502,071 | 3,110,710..4,702,121 | 2.22 | 11.3x |
| 10,000 | ytm | `scalar` | 51,536 | 51,111..52,566 | 194.04 | 1.0x |
| 10,000 | ytm | `numpy` | 82,055 | 81,275..83,271 | 121.87 | 1.6x |
| 10,000 | ytm | `numba` | 429,120 | 419,071..443,211 | 23.30 | 8.3x |
| 10,000 | risk | `scalar` | 164,306 | 162,908..170,788 | 60.86 | 1.0x |
| 10,000 | risk | `numpy` | 387,163 | 379,957..402,565 | 25.83 | 2.4x |
| 10,000 | risk | `numba` | 4,001,441 | 3,546,477..4,218,875 | 2.50 | 24.4x |
| 100,000 | price | `scalar` | 397,931 | 389,779..412,557 | 251.30 | 1.0x |
| 100,000 | price | `numpy` | 660,012 | 631,131..674,646 | 151.51 | 1.7x |
| 100,000 | price | `numba` | 3,856,284 | 3,770,398..4,015,693 | 25.93 | 9.7x |
| 100,000 | ytm | `scalar` | 51,203 | 51,097..51,593 | 1953.01 | 1.0x |
| 100,000 | ytm | `numpy` | 77,365 | 76,555..79,955 | 1292.58 | 1.5x |
| 100,000 | ytm | `numba` | 424,281 | 421,906..434,989 | 235.69 | 8.3x |
| 100,000 | risk | `scalar` | 164,788 | 163,240..166,138 | 606.84 | 1.0x |
| 100,000 | risk | `numpy` | 367,359 | 362,749..379,397 | 272.21 | 2.2x |
| 100,000 | risk | `numba` | 3,697,063 | 3,409,839..3,918,772 | 27.05 | 22.4x |
| 1,000,000 | price | `numpy` | 661,504 | 613,028..701,021 | 1511.71 | — |
| 1,000,000 | price | `numba` | 3,899,846 | 3,833,668..3,949,261 | 256.42 | — |
| 1,000,000 | ytm | `numpy` | 78,944 | 77,126..79,110 | 12667.17 | — |
| 1,000,000 | ytm | `numba` | 425,271 | 424,216..428,268 | 2351.44 | — |
| 1,000,000 | risk | `numpy` | 366,333 | 358,458..375,516 | 2729.76 | — |
| 1,000,000 | risk | `numba` | 3,629,705 | 3,576,139..3,663,629 | 275.50 | — |

## Single-Bond Latency — Cached Schedule (Windows Host (AMD64))

| Backend | Reps | p50 (us) | p95 (us) | p99 (us) |
|---|---:|---:|---:|---:|
| `scalar` | 1,500 | 7.20 | 7.70 | 12.30 |
| `numpy` | 1,500 | 45.40 | 76.91 | 135.31 |
| `numba` | 1,500 | 23.30 | 36.60 | 80.11 |

## YTM Solver Convergence Telemetry — 10,000 Bonds (Windows Host (AMD64))

| Backend | Mean Newton Iters | Max Iters | Brent Count | Brent Rate |
|---|---:|---:|---:|---:|
| `numpy` | 4.82 | 7 | 0 | 0.00% |
| `numba` | 4.82 | 7 | 0 | 0.00% |

## Ingestion, Bootstrap & Peak Memory (Windows Host (AMD64))

- **CSV Ingestion (2,000 rows):** 25,324 rows/s (min 17,462..max 26,114)
- **XLSX Ingestion (2,000 rows):** 6,551 rows/s (min 6,352..max 7,358)
- **Par-Curve Bootstrap (`monotone_convex`):** median 70.65 ms (min 70.25 .. max 70.73 ms)
- **Par-Curve Bootstrap (`log_linear_df`):** median 2.11 ms (min 2.04 .. max 2.64 ms)
- **Peak Traced Memory (`batch_10000`):** `27.43 MB`
- **Peak Traced Memory (`batch_100000`):** `274.28 MB`

## 10x Scale Bottleneck Analysis: 100k -> 1M (Windows Host (AMD64))

| Scale | Cached Prep (s) | Numba Risk (s) | Total (s) | End-to-End (bonds/s) | Prep Share | Peak Mem (MB) |
|---:|---:|---:|---:|---:|---:|---:|
| 100,000 | 1.910 | 0.0285 | 1.939 | 51,581 | 98.5% | 329.42 |
| 1,000,000 | 5.465 | 0.2817 | 5.747 | 174,015 | 95.1% | 2796.17 |

### `cProfile` Top Hotspots at Target Scale

| Function | Calls | Total Time (s) | Cumulative Time (s) |
|---|---:|---:|---:|
| `backends.py:66(prepare_cashflow_batch)` | 1 | 0.320 | 0.842 |
| `schedule_cache.py:110(get_or_compute)` | 100,000 | 0.214 | 0.430 |
| `schedule_cache.py:18(_fast_schedule_key)` | 100,000 | 0.165 | 0.168 |
| `schedule_cache.py:138(get_cached_cashflow_times)` | 100,000 | 0.071 | 0.501 |
| `numba_kernels.py:309(numba_risk_batch)` | 1 | 0.025 | 0.025 |
| `~:0(<method 'get' of 'dict' objects>)` | 100,000 | 0.019 | 0.019 |
| `~:0(<method 'move_to_end' of 'collections.OrderedDict' objects>)` | 100,000 | 0.017 | 0.017 |
| `~:0(<method '__exit__' of '_thread.RLock' objects>)` | 100,000 | 0.012 | 0.012 |

**Identified Bottlenecks:** Dual bottlenecks govern 100k -> 1M end-to-end scale: (1) row-wise CSV/XLSX ingestion and Pydantic validation (dominates full file-to-price wall time) and (2) Python schedule construction / SoA padding (>95% of cached/cold compute time), while compiled Numba kernels finish in milliseconds.

**10x Remediation Roadmap:**
1. Implement vectorized columnar parsing + optional pyarrow/polars fast CSV reader prior to batch model construction to lift ingestion >10x.
2. Extend fast-path schedule builder (_try_fast_regular_schedule) and cache immutable CashFlowBatch arrays per portfolio hash across repeated shocks.
3. Parallelize cold heterogeneous schedule construction via multiprocessing.Pool chunks.
4. Pack cash flows into CSR (Compressed Sparse Row) NumPy/Arrow buffers instead of dense (N, M) zero-padded matrices, moving residual date math to Rust/PyO3.
