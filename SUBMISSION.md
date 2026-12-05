Submission Header: Problem 1 – High-Precision Bond Pricing Engine
Candidate Name: Nikhil Agarwal
Institution & Roll Identifier: VIT Chennai | 23BCE1596
GitHub Repository Link: https://github.com/nikhil-agarwal9829/yubi-challenge
Target Commit Hash: <TO BE FILLED AT FREEZE>

## 1. Problem Definition

Bondsmith is a deterministic, high-throughput fixed-income engine that ingests messy multi-format market files into canonical instruments, executes calendar-aware schedules and risk valuation, bootstraps yield curves, and solves auction clearing. It addresses "price elasticity" in both senses: yield-price elasticity ($-D_{\text{mod}} \cdot y$) and auction price elasticity of demand ($\varepsilon_d = \%\Delta Q / \%\Delta P$).

## 2. Solution Approach with Use Case

**Workflow:** Drop `CSV`/`TSV`/`JSON`/`JSONL`/`YAML`/`XLSX` files into `make run DATA=...` or upload via API -> sniffer detects format, maps aliases, infers column units, quarantines bad rows into `ingestion_report.json` -> prices portfolio (`results.csv`/`results.json`) via deterministic fallback (`quote -> input curve -> CLI/env/config -> bundled defaults with warnings & quote_source="default_yield"`) -> bootstraps curves, shocks scenarios, clears bids -> writes `output_hash.txt`.

**Key Decisions:**
1. *QuantLib as test-only oracle:* Keeps containers compact (`764 MB`), avoids C++ runtime coupling, and preserves Python/Numba clarity.
2. *Column-level unit inference + quarantine vs cell guessing:* Infers `%`/`decimal`/`bps` once per column unless suffixed, preventing low-coupon mispricing without silent failures.
3. *Three backends (`scalar`/`numpy`/`numba`):* Maintains readable scalar reference parity (`< 1e-12`) with JIT kernels.

## 3. User Interface Design

1. **CLI (`bondsmith`):** `run`, `price`, `yield`, `cashflows`, `ingest`, `demand`, `scenario`, `simulate`, `bench`, `serve`.
2. **REST API (`/api/v1/*`):** 14 FastAPI endpoints rejecting `NaN`/`Infinity` (`422`) and returning RFC 7807 `problem+json` without leaked paths.
3. **Offline Web UI (`localhost:8000`):** Vendored Alpine.js/Chart.js SPA with six views: **Pricer**, **Batch Upload**, **Market & Curves**, **Scenarios**, **Demand**, and **System**.

## 4. System Architecture & Technical Approach

**Maths:** Periodic dirty price $P_{\text{dirty}}(y)=\sum CF_k(1+y/f)^{-ft_k}$ using QuantLib sequential $\Delta t_k=\text{DCF}(a_k,p_k)-\text{DCF}(a_k,d_{k-1})$, preserving `30/360` day-31 and holiday shifts; clean $=P_{\text{dirty}}-\text{AI}$. Safeguarded Newton YTM with overflow-safe Brent fallback; analytic duration, convexity, DV01. Dated-schedule par bootstrap (monotone-convex, log-linear DF, cubic/linear zero), deterministic variable-projection NSS fit, Brent Z-spread. Auction clearing with $\pm bp$ arc elasticity (`demand_per_bp`) and PAVA+PCHIP point elasticity.

**Data Structures:** Pydantic v2 canonical models enforce ingestion boundaries; `Registry[T]` makes day counts, BDCs, calendars, presets single-class plugins; `(N, M)` Struct-of-Arrays tensors + LRU `SCHEDULE_CACHE` power branch-free `@njit` batch loops.

## 5. Invariants, Concurrency & Edge Conditions

**Proven Invariants:** Monotone/convex price vs yield; `Price(YTM(P))==P`; `coupon==yield` on coupon date gives clean `100`; accrued bounds; pull-to-par; par bonds reprice to `100` (`< 1e-8`) off bootstrapped curves across 9 tenors × 4 interpolators; `500`-bond Decimal oracle (`< 1e-9`); backend + `PYTHONHASHSEED` subprocess + Windows/Linux bit-identical hash (`7b5c3d22...`); downward demand, pro-rata ties, linear demand (`< 1e-6`), bid-splitting invariance.

**Edges & Concurrency:** Handles Feb 29/EOM, day-31 `30/360`, short/long stubs, ex-dividend negative accrued, `NaN`/`Infinity` API fuzzing, corrupt files. Pure pricing functions plus an `RLock`-protected LRU schedule cache; no shared mutable state in the math.

## 6. Empirical Benchmarks & Performance Metrics

Sources: [results.json](benchmarks/results.json), [parity_report.json](benchmarks/parity_report.json), [RUN_TIMES.md](docs/RUN_TIMES.md) (seeded `seed=42`; Windows 11 16-core AMD64 vs Linux `x86_64` Docker / CI `ubuntu-latest`):

|Metric|Environment|Measured Result|
|---|---|---|
|100k CSV File-to-Price (`numba`)|Windows Host AMD64|13,889 bonds/s (`7.20 s`; ingest `5.08 s`)|
|Cold E2E `100k` Regular Fast Path|Windows Host AMD64|46,872 bonds/s (`2.13 s`)|
|Cold E2E `10k` / Warm Kernel (`numba`)|Linux Docker `x86_64`|8,898 bonds/s / 4.82M price, 4.64M risk, 501.6k YTM/s|
|Single-Bond p50 / Cold JIT|Windows Host AMD64|`scalar` 7.20 µs, `numba` 23.30 µs / 2.65 s|
|QuantLib 1.44 Parity (2,000 bonds)|CI `full-proof`|Max clean 2.501e-12, accrued 1.243e-14, YTM 9.767e-14|
|CI Evaluator `make run` / Image|GitHub Actions `daa516f`|`101 s` (`1m 41s` `evaluator-run`) / `764 MB`|

## 7. Trade-Off Analysis & Scalability Limits

- **`float64` + 50-digit Decimal oracle vs Decimal everywhere:** Native NumPy/Numba batch throughput while auditing rounding tails continuously.
- **Dense `(N, M)` SoA padding vs jagged lists:** Contiguous SIMD/Numba access costs `274 MB` RAM at `100k` (`2.8 GB` at `1M`).
- **Two 10x Bottlenecks & Fixes:** (1) Row-wise CSV/XLSX ingestion takes `70.5%` of pipeline time -> adopt PyArrow/Polars columnar parsing. (2) Python schedule prep takes `95.1%–98.5%` of compute time (`100k`–`1M`) -> pre-cache CSR `CashFlowBatch` buffers, parallelize prep, move date math to PyO3.

## 8. AI Assistance Audit Log

**Tools:** Google Antigravity (`Gemini 4 Hydrogen High`) for implementation and test generation; Claude for independent quantitative review and adversarial verification.

1. **Per-cell rate inference (`normalise_rate`):** `"1.5"` scaled to `1.5%` while `"1"` became `100%`. *Caught:* manual CSV review. *Fix:* single per-column unit scan + suffix override + bounds/invariance tests.
2. **Demand elasticity window & log-log tail:** Count brackets (`±len/4`) and OLS tail gave `-204`/`-415` vs `-62.6`. *Caught:* manual sample-book audit. *Fix:* real-pricer `±bp` window, PAVA+PCHIP slope, `demand_per_bp` + linear/splitting guards.
3. **Malformed Docker digest (`71` hex chars):** Evaluator CI failed in `9s`. *Fix:* exact 64-hex digest + `scripts/check_pins.py`.
4. **Decimal `ACT/ACT_ICMA` holiday extensions:** Missing notional sub-period split caught by 500-bond Decimal cross-check (`3.68e-6` diff); fixed via `12/f`-month interval splitting.

Total **19 logged entries** in [`docs/AI_AUDIT_LOG.md`](docs/AI_AUDIT_LOG.md).
