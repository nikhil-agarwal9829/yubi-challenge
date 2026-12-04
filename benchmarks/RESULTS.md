# Bondsmith Performance Benchmarks

- **Mode:** `full` (repeats: `5`, median [min, max])
- **CPU:** Intel64 Family 6 Model 183 Stepping 1, GenuineIntel (16 cores)
- **Runtime:** Python 3.11.6, NumPy 2.4.6, Numba 0.68.1, Docker=False
- **Default Batch Backend:** `numba`
- **Numba Cold JIT Compile:** `6.10 s` (empty cache; pre-warmed in Docker)

## Kernel Throughput (Precomputed SoA Schedules)

| Scale | Operation | Backend | Median (bonds/s) | Min..Max (bonds/s) | Median (ms) | Speedup |
|---:|---|---|---:|---:|---:|---:|
| 1,000 | price | `scalar` | 74,823 | 60,706..138,416 | 13.36 | 1.0x |
| 1,000 | price | `numpy` | 432,414 | 78,712..504,694 | 2.31 | 5.8x |
| 1,000 | price | `numba` | 1,350,257 | 1,016,777..1,806,358 | 0.74 | 18.0x |
| 1,000 | ytm | `scalar` | 12,150 | 11,374..12,248 | 82.30 | 1.0x |
| 1,000 | ytm | `numpy` | 33,541 | 22,523..40,192 | 29.81 | 2.8x |
| 1,000 | ytm | `numba` | 101,801 | 66,981..137,291 | 9.82 | 8.4x |
| 1,000 | risk | `scalar` | 47,386 | 41,456..60,129 | 21.10 | 1.0x |
| 1,000 | risk | `numpy` | 255,122 | 245,640..260,322 | 3.92 | 5.4x |
| 1,000 | risk | `numba` | 1,630,258 | 1,556,178..1,652,346 | 0.61 | 34.4x |
| 10,000 | price | `scalar` | 148,017 | 134,225..161,075 | 67.56 | 1.0x |
| 10,000 | price | `numpy` | 373,247 | 346,090..418,694 | 26.79 | 2.5x |
| 10,000 | price | `numba` | 1,762,549 | 1,562,646..1,957,637 | 5.67 | 11.9x |
| 10,000 | ytm | `scalar` | 15,359 | 11,474..18,507 | 651.09 | 1.0x |
| 10,000 | ytm | `numpy` | 28,850 | 25,409..31,226 | 346.62 | 1.9x |
| 10,000 | ytm | `numba` | 93,091 | 67,064..108,877 | 107.42 | 6.1x |
| 10,000 | risk | `scalar` | 62,881 | 34,938..68,533 | 159.03 | 1.0x |
| 10,000 | risk | `numpy` | 207,803 | 164,453..212,794 | 48.12 | 3.3x |
| 10,000 | risk | `numba` | 1,372,778 | 776,699..1,394,661 | 7.28 | 21.8x |
| 100,000 | price | `scalar` | 117,539 | 84,875..133,030 | 850.78 | 1.0x |
| 100,000 | price | `numpy` | 345,292 | 227,336..402,349 | 289.61 | 2.9x |
| 100,000 | price | `numba` | 1,314,283 | 1,173,266..1,391,016 | 76.09 | 11.2x |
| 100,000 | ytm | `scalar` | 14,275 | 13,776..16,283 | 7005.14 | 1.0x |
| 100,000 | ytm | `numpy` | 31,190 | 28,696..33,959 | 3206.16 | 2.2x |
| 100,000 | ytm | `numba` | 126,308 | 90,049..156,826 | 791.71 | 8.8x |
| 100,000 | risk | `scalar` | 48,535 | 46,668..53,886 | 2060.38 | 1.0x |
| 100,000 | risk | `numpy` | 141,033 | 125,443..240,202 | 709.05 | 2.9x |
| 100,000 | risk | `numba` | 838,585 | 652,796..911,838 | 119.25 | 17.3x |
| 1,000,000 | price | `numpy` | 332,734 | 261,859..570,593 | 3005.40 | — |
| 1,000,000 | price | `numba` | 1,171,571 | 1,007,006..1,349,364 | 853.55 | — |
| 1,000,000 | ytm | `numpy` | 33,001 | 31,646..33,496 | 30302.18 | — |
| 1,000,000 | ytm | `numba` | 121,721 | 118,505..176,693 | 8215.49 | — |
| 1,000,000 | risk | `numpy` | 168,940 | 130,672..199,230 | 5919.25 | — |
| 1,000,000 | risk | `numba` | 1,560,029 | 1,419,525..1,583,602 | 641.01 | — |

## Single-Bond Latency (Cached Schedule)

| Backend | Reps | p50 (us) | p95 (us) | p99 (us) |
|---|---:|---:|---:|---:|
| `scalar` | 1,500 | 18.40 | 20.50 | 52.06 |
| `numpy` | 1,500 | 134.80 | 243.92 | 388.19 |
| `numba` | 1,500 | 72.90 | 140.50 | 227.72 |

## YTM Solver Convergence Telemetry (10,000 Bonds)

| Backend | Mean Newton Iters | Max Iters | Brent Count | Brent Rate |
|---|---:|---:|---:|---:|
| `numpy` | 4.82 | 7 | 0 | 0.00% |
| `numba` | 4.82 | 7 | 0 | 0.00% |

## Ingestion, Bootstrap & Peak Memory (`tracemalloc`)

- **CSV Ingestion (2,000 rows):** 9,913 rows/s (min 7,776..max 10,411)
- **XLSX Ingestion (2,000 rows):** 1,800 rows/s (min 1,380..max 2,184)
- **Par-Curve Bootstrap (`monotone_convex`):** median 298.34 ms (min 154.75 .. max 402.07 ms)
- **Par-Curve Bootstrap (`log_linear_df`):** median 7.30 ms (min 6.77 .. max 9.07 ms)
- **Peak Traced Memory (`batch_10000`):** `27.43 MB`
- **Peak Traced Memory (`batch_100000`):** `274.28 MB`

## 10x Scale Bottleneck Analysis (`100k -> 1M`)

| Scale | Cached Prep (s) | Numba Risk (s) | Total (s) | End-to-End (bonds/s) | Prep Share | Peak Mem (MB) |
|---:|---:|---:|---:|---:|---:|---:|
| 100,000 | 5.222 | 0.0739 | 5.296 | 18,883 | 98.6% | 329.44 |
| 1,000,000 | 15.648 | 0.7857 | 16.433 | 60,852 | 95.2% | 2796.17 |

### `cProfile` Top Hotspots at Target Scale

| Function | Calls | Total Time (s) | Cumulative Time (s) |
|---|---:|---:|---:|
| `backends.py:66(prepare_cashflow_batch)` | 1 | 0.961 | 2.456 |
| `schedule_cache.py:138(get_cached_cashflow_times)` | 100,000 | 0.649 | 1.422 |
| `schedule_cache.py:110(get_or_compute)` | 100,000 | 0.391 | 0.773 |
| `schedule_cache.py:18(_fast_schedule_key)` | 100,000 | 0.187 | 0.197 |
| `~:0(<method 'get' of 'dict' objects>)` | 100,000 | 0.091 | 0.091 |
| `~:0(<method 'move_to_end' of 'collections.OrderedDict' objects>)` | 100,000 | 0.066 | 0.066 |
| `numba_kernels.py:309(numba_risk_batch)` | 1 | 0.063 | 0.063 |
| `~:0(<built-in method builtins.len>)` | 200,003 | 0.046 | 0.046 |

**Identified Bottleneck:** Python per-bond schedule key serialization + SoA copy/padding dominates (>90% of end-to-end cached runtime at 100k-1M), whereas compiled Numba valuation/YTM/risk kernels run in milliseconds.

**10x Remediation Roadmap:**
1. Cache immutable CashFlowBatch arrays per portfolio hash (eliminates date recalculation on repeated shocks).
2. Parallelize cold schedule generation with multiprocessing.Pool over bond chunks.
3. Store cash flows in contiguous Apache Arrow / NumPy CSR buffers instead of Python tuple lists.
4. Move residual schedule date generation + CSR packing into a Rust/PyO3 extension for >10M bonds/s cold-to-warm.
