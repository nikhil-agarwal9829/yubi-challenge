# Bondsmith Technical Defense Notes

Reference notes on architectural trade-offs, performance characteristics, and correctness guarantees for live technical defense. All host figures below come verbatim from `benchmarks/RESULTS.md` (`Windows Host (AMD64)`, 5 repeats).

---

## 1. Why `scalar` Beats `numba` on Single-Bond Latency (7.20 us vs 23.30 us)

- **`scalar` (`7.20 us` p50, `12.30 us` p99, cached schedule):** Reads precomputed Python lists `(times, amounts)` directly inside `dirty_price_from_times`, allocates one `PricingResult`, and avoids NumPy array allocation or JIT dispatcher checks.
- **`numba` (`23.30 us` p50) and `numpy` (`45.40 us` p50):** Every `price_single` call allocates Struct-of-Arrays (SoA) NumPy buffers (`np.zeros((1, M))`), validates dtypes/shapes, and crosses Numba's C-FFI/unboxing bridge before running ~1 us of LLVM arithmetic.
- **Dispatch Rule:** Single-bond `price_bond(...)` defaults to `scalar` (lowest tail latency for interactive single-bond queries), whereas batch `price_batch(...)` and `run_folder(...)` default to `numba` (or `numpy`), amortizing dispatch over `N` bonds to reach **3.63M–4.55M bonds/s** on warm `price`/`risk` kernels and **424k–434k bonds/s** on Newton YTM solving.

---

## 2. Three Measurement Tiers (Why End-to-End != Kernel Throughput)

1. **Kernel Throughput (Warm SoA Schedule Cache):** Measures pure discounting / YTM root-finding / analytic risk speed (`numba` `3.90M–4.55M` bonds/s `price`, `3.63M–4.18M` bonds/s `risk`, `424k–434k` bonds/s `ytm`).
2. **End-to-End from `TermSheet`s (`use_cache=False`, Cold Schedules):** Includes date math, calendar holiday lookups, day-count fractions, and SoA padding (`2,759–6,006 bonds/s` on heterogeneous conventions; lifted **7.8x** at `100k` to **`46,872 bonds/s`** via the `_try_fast_regular_schedule` + `FastCashFlow` O(remaining) fast path for unadjusted regular fixed-coupon bonds).
3. **Full File-to-Price Pipeline (`100k` CSV on Disk):** Adds file sniffing, CSV parsing, column alias normalization, Decimal rate scaling, and Pydantic v2 validation (`5.08 s` ingest at **19,701 rows/s** + `2.59 s` cold schedule & risk = **`7.20 s`** total / **`13,889 bonds/s`** end-to-end).

---

## 3. Operation Scope Consistency (`risk` strictly >= `price`)

- **`price`:** Schedule valuation (`clean_price`, `dirty_price`, `accrued_interest`) with `compute_risk=False`.
- **`risk`:** Strict superset of `price` (`risk ⊇ price`): computes full valuation **plus** `macaulay_duration`, `modified_duration`, `convexity`, `dv01`, and `yield_elasticity` (`compute_risk=True`).
- `_interleaved_kernel_bench` runs 10 sub-loops at `1k` (eliminating sub-millisecond clock noise) and interleaves `price -> ytm -> risk` inside every repeat after explicit `gc.collect()`, preventing CPU boost/thermal drift from inverting `price` vs `risk` (`risk` > `price` duration at all scales `1k..1M`).

---

## 4. 10x Scaling Bottlenecks (`100k -> 1M`) & Remediations

- **Bottleneck 1 — Ingestion (70.5% of `100k` file-to-price wall time):** `19,701 rows/s` on `100k` CSV (`25,324 rows/s` on 2k CSV, `6,551 rows/s` on 2k XLSX) due to row-wise string normalisation and Pydantic v2 model construction. Remediation: vectorized columnar normalization and an optional `pyarrow`/`polars` fast CSV path prior to batch validation.
- **Bottleneck 2 — Schedule Construction & SoA Packing (95.1%–98.5% of `100k->1M` compute time):** Implemented `_try_fast_regular_schedule` (`46,872 bonds/s` cold regular at `100k`), `__slots__`-based `FastCashFlow`, `_days_in_month` integer tuple arithmetic, and LRU `ScheduleCache`. Remaining speedup comes from `multiprocessing.Pool` cold schedule sharding and CSR sparse cash-flow arrays / Rust PyO3 packing.

---

## 5. Correctness, QuantLib Parity & Backend Determinism

- All three backends (`scalar`, `numpy`, `numba` with `fastmath=False`) agree within `< 1e-12` on clean price, dirty price, accrued interest, Macaulay/modified duration, convexity, and YTM.
- `run_folder` strips the runtime `"backend"` execution label before hashing `results`, guaranteeing bit-identical `output_sha256` across `scalar`, `numpy`, and `numba` and across Windows Host and Linux Docker.
