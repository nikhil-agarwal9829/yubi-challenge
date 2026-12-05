# Bondsmith — High-Precision Bond Pricing Engine

[![CI](https://github.com/nikhil-agarwal9829/yubi-challenge/actions/workflows/ci.yml/badge.svg)](https://github.com/nikhil-agarwal9829/yubi-challenge/actions/workflows/ci.yml)
[![Evaluator](https://github.com/nikhil-agarwal9829/yubi-challenge/actions/workflows/evaluator.yml/badge.svg)](https://github.com/nikhil-agarwal9829/yubi-challenge/actions/workflows/evaluator.yml)

Deterministic, schema-tolerant fixed-income valuation engine covering market curve bootstrapping, complex term-sheet conventions, day-count fractions, cash-flow schedules, multi-backend batch pricing, scenario shocks, and primary auction price elasticity of demand.

---

## 1. Run in One Command

```bash
make run
```

No-`make` Docker alternative:

```bash
docker build --target test -t bondsmith:test . && docker run --rm bondsmith:test
```

What `make run` executes inside the pinned Linux container (as non-root user `bondsmith` with pre-warmed Numba cache):
1. Ingests `data/sample/` (1,000 simulated bonds across presets, 6 curated term sheets, quotes, par curve, bid book, and 7 messy chaos files across 6 formats).
2. Prices all accepted instruments, runs primary demand clearing and curve shock scenarios, and emits a deterministic SHA-256 output hash.
3. Executes the quick pytest verification suite (`BONDSMITH_TEST_PROFILE=quick`) and a minimal 2,000-bond Numba smoke benchmark with a per-stage timing breakdown.

- **Measured GitHub Actions Evaluator CI time (`d2dc1bd`):** [`1m 32s` (`92.0s`, full `evaluator.yml` workflow `1m 36s`)](https://github.com/nikhil-agarwal9829/yubi-challenge/actions/runs/47512903098); plain Docker one-liner `1m 2s` (`62.0s`). Local `mingw32-make run` rebuild + run on Windows Docker Desktop: `104.04s` script total (`111.18s` wall clock; `36.18s` warm container run). See [`docs/RUN_TIMES.md`](docs/RUN_TIMES.md).

To build and launch the FastAPI server and offline Web UI at `http://localhost:8000`:

```bash
make serve
```

---

## 2. Evaluate on Your Own Data

Point `make run` or Docker directly at any directory containing bond term sheets, quotes, curves, or bid books:

```bash
make run DATA=/path/to/folder OUT=./out
make run DATA=/path/to/folder OUT=./out VALUATION_DATE=2026-12-08 DEFAULT_YIELD=0.0725
```

Plain Docker equivalent (POSIX; on Windows PowerShell use `${PWD}`):

```bash
docker run --rm -e BONDSMITH_VALUATION_DATE=2026-12-08 -e BONDSMITH_DEFAULT_YIELD=0.0725 \
  -v "/path/to/folder:/data:ro" -v "/path/to/out:/out" bondsmith:test run --input /data --out /out
```

- **Accepted formats:** `.csv`, `.tsv`, `.json`, `.jsonl`, `.yaml`, `.yml`, `.xlsx`.
- **Deterministic Fallback Chain (never calls `date.today()`):**
  - *Settlement date:* `quote.settlement_date` → `quote.trade_date + settlement_days` → `--valuation-date` / `BONDSMITH_VALUATION_DATE` (`VALUATION_DATE=...`) → `config.yaml` in input folder → curve `as_of_date` in input folder → bundled `data/sample/config.yaml` (`2026-12-04`) with a **loud warning** in the run summary and `ingestion_report.json`.
  - *Pricing input:* per-bond `quote` (`yield` / `clean_price` / `dirty_price` / `spread_bps`) → curve file in input folder (`price_off_curve`, `quote_source="curve"`) → `--default-yield` / `BONDSMITH_DEFAULT_YIELD` (`DEFAULT_YIELD=...`) / input `config.yaml` `default_sample_yield` → bundled `data/sample/config.yaml` `default_sample_yield` (`0.074563`), flagged per bond as `quote_source="default_yield"` with a **loud warning**.
- **Written artifacts (`OUT`):**
  - `results.csv` and `results.json` — clean/dirty price, accrued interest, YTM, Macaulay/modified duration, convexity, DV01, yield elasticity, Z-spread.
  - `ingestion_report.json` — column mappings, inferred rate units, per-row default warnings, quarantined rows with exact reasons, ignored columns with fuzzy suggestions.
  - `demand.json` — clearing price/yield, allocation summary, economic arc/point elasticity, `demand_per_bp`, bid-yield dispersion (when bid book is present).
  - `scenario.json` — curve shock revaluation summary (`0 bp`, `+100 bp`, steepener, flattener, spread shocks).
  - `output_hash.txt` — canonical SHA-256 digest of pricing, demand, and scenario outputs (backend-independent).

---

## 3. Web UI Screenshots

All 6 views are served directly from vendored static files (`src/bondsmith/web/`) with zero Node build steps and zero external CDN requests:

| Pricer (Light Mode) | Batch Upload & Ingestion Audit | Market & Bootstrapped Curves |
|---|---|---|
| ![Pricer](docs/screenshots/01_pricer_light.png)<br>*Live pricing, risk sensitivities, and cash-flow table with settled badges.* | ![Batch Upload](docs/screenshots/02_batch_upload.png)<br>*Drag-and-drop messy multi-format ingestion, quarantine log, and column audit.* | ![Market & Curves](docs/screenshots/03_market_curves.png)<br>*Par/zero/discount curve bootstrapping, NSS fit diagnostics, and Z-spread solver.* |

| Portfolio Curve-Shock Scenarios | Primary Auction Demand Elasticity | System & Verification Status (Dark Mode) |
|---|---|---|
| ![Scenarios](docs/screenshots/04_scenarios_steepener.png)<br>*Steepener/flattener/parallel revaluation vs duration+convexity approximation.* | ![Demand](docs/screenshots/05_demand.png)<br>*Stepwise demand book, uniform clearing yield/price, and ±bp arc/PCHIP elasticity.* | ![System](docs/screenshots/06_system_dark.png)<br>*Runtime pinning, git SHA, QuantLib 2,000-bond parity summary, and benchmarks.* |

---

## 4. What It Does

- **Market Data & Yield Curves (`curves/`):** Bootstraps zero/discount curves from par instruments using real dated cash-flow schedules (`monotone_convex`, `log_linear_df`, `linear_zero`, `cubic_zero`), fits Nelson-Siegel-Svensson (NSS) curves, solves Z-spreads (`price = sum(CF_k * DF(t_k) * exp(-z * t_k))`), and revalues portfolios under parallel, twist (steepener/flattener), butterfly, and spread shocks (`scenarios/`).
- **Complex Term-Sheet Conventions (`conventions/`):** Strategy registries for 5 business-day rules (`Unadjusted`, `Following`, `ModifiedFollowing`, `Preceding`, `ModifiedPreceding`), offline CSV calendars (`WeekendsOnly`, `IN_NSE`, `US_SIFMA`), market presets (`IN_GSEC`, `IN_TBILL`, `IN_CORP_SEBI`, `US_TSY`, `EUROBOND`), short/long front & back stubs, `end_of_month`, ex-coupon / record-date cutoffs, step-up coupons, amortising principal schedules, premium redemption, and Indian T-Bills (`ACT/365F` true yield).
- **Day-Count Fractions (`conventions/day_count.py`):** Registered strategies for `ACT/365F`, `ACT/360`, `30/360_US`, `30/360_US_SIA`, `30E/360`, `ACT/ACT_ICMA`, `ACT/ACT_ISDA`, and `ACT/365L` (ISDA 2006 §4.16).
- **Cash-Flow Schedules (`schedule/`):** Backward (default) and forward generation supporting explicit `first_coupon_date`, `penultimate_coupon_date`, step-up coupons, amortising paydowns, separate coupon vs maturity BDCs (`IN_GSEC` / `IN_CORP_SEBI` maturity `Preceding`), and `ACT/ACT_ICMA` notional reference bounds.
- **Price Elasticity (Both Fixed-Income Senses):**
  1. **Yield-price elasticity (`pricing/risk.py`):** $E_y = (\partial P / P) / (\partial y / y) = -D_{\text{mod}} \cdot y$ alongside Macaulay duration, modified duration, convexity, and DV01.
  2. **Price elasticity of demand (`demand/`):** Primary auction uniform/discriminatory clearing, pro-rata tie allocation, explicit ±bp yield-window arc elasticity (`±5`, `±10`, `±25 bp` mapped via the real pricer), smoothed PAVA+PCHIP point elasticity at clearing, `demand_per_bp`, and bid-yield SD/IQR dispersion.
- **Determinism & Throughput (`pricing/backends.py`):** Fixed seeds (`PYTHONHASHSEED=0`), LF-only file writers, zero wall-clock calls in `src/`, and three parity-verified backends (`scalar`, `numpy`, `numba`) plus an LRU `SCHEDULE_CACHE`.

---

## 5. Architecture

```mermaid
flowchart LR
    A[Raw Files: CSV/TSV/JSON/JSONL/YAML/XLSX] --> B[ingest: Sniffer, Aliases, Normaliser, Quarantine]
    B --> C[domain: Canonical Pydantic v2 Models]
    C --> D[conventions & schedule: Plugins, Calendars, Stubs, Coupons]
    D --> E[pricing: scalar / numpy SoA / numba @njit + Schedule Cache]
    C --> F[curves & scenarios: Bootstrap, NSS, Z-Spread, Curve Shocks]
    C --> G[demand: Auction Clearing & Arc/PCHIP Elasticity]
    E --> H[Outputs: CLI / FastAPI + RFC 7807 / Static Web UI]
    F --> H
    G --> H
```

### Package Map (`src/bondsmith/`)

| Package / Module | Responsibility |
|---|---|
| `domain/` | Canonical Pydantic v2 models (`TermSheet`, `Quote`, `CurvePoint`, `Bid`, `CashFlow`, `PricingResult`, `IngestionReport`, `DemandResult`, `ScenarioResult`), finite floats, typed errors |
| `ingest/` | Delimiter/format sniffer, streaming readers, fuzzy + `aliases.yaml` header mapper, column-level rate unit inference, Indian/ISO date & number normalisers, quarantine pipeline |
| `conventions/` | Generic typed `Registry[T]`, 8 day-count classes, 5 BDC rules, offline holiday CSV calendars, 5 market presets |
| `schedule/` | Backward/forward coupon date generator, short/long stubs, step-up coupons, amortising schedules, premium redemption |
| `pricing/` | Compounded periodic pricing (`scalar`), 50-digit `decimal_oracle`, safeguarded Newton + Brent YTM solver, risk Greeks, T-Bill pricer, `SCHEDULE_CACHE`, `numpy` SoA & `numba` kernels |
| `curves/` | Real-schedule par-curve bootstrap, 4 curve interpolators, deterministic variable-projection NSS curve fitter, Z-spread solver |
| `demand/` | Bid-book normalization, uniform/discriminatory clearing engine, economic ±bp arc & PAVA+PCHIP point elasticity |
| `scenarios/` | Curve shock parser (`+100bp`, `steepener`, `flattener`, `butterfly`, `spread:+150bp`) and full-reval vs Taylor P&L attribution |
| `sim/` | Seeded synthetic universe generator, NSS base + Vasicek/PCA dynamics, bid books, and 6-format messy chaos generator |
| `api/` & `web/` | FastAPI `/api/v1/*` service with strict `FiniteFloat` schemas, RFC 7807 `problem+json` handlers, and no-build vendored Alpine.js + Chart.js UI |
| `cli.py`, `runner.py`, `benchmark.py`, `output.py` | Lazy Typer CLI, deterministic `run_folder` pipeline + SHA-256 hashing, multi-tier benchmark suite, LF-only file writers |

---

## 6. Input Handling & Quarantine

Core pricing math never touches raw strings (`raw file -> ingest -> canonical model -> engine -> result`).

1. **Formats & Record Detection:** Supports `.csv`, `.tsv`, `.json`, `.jsonl`, `.yaml`, `.yml`, and `.xlsx`; auto-classifies files into `term_sheet`, `quote`, `term_sheet+quote`, `curve`, or `bidbook`.
2. **Canonical Schemas (Minimum Required vs Optional Fields):**
   - `TermSheet` requires `bond_id`, `issue_date`, `maturity_date`; optional defaults resolve from `preset` / `market` (`coupon_rate`, `frequency`, `day_count`, `business_day_convention`, `calendar`, `face_value`, `end_of_month`, stubs, `ex_coupon_days`, `coupon_steps`, `amortisation_schedule`, `redemption_value`, `call_schedule`, `put_schedule`).
   - `Quote` requires `bond_id` (+ `clean_price`, `dirty_price`, `yield_rate`, `spread_bps`, `settlement_date`, etc.).
   - `CurvePoint` requires `as_of_date`, `tenor_years` (+ `par_yield`, `zero_rate`, `discount_factor`).
   - `Bid` requires `investor_id`, `quantity` (+ `bid_price` or `bid_yield`).
3. **Header Mapping & Passthrough Audit:** [`aliases.yaml`](src/bondsmith/ingest/aliases.yaml) maps known desk column names; unmapped columns fall back to `rapidfuzz` matching (similarity `>= 75`). Unrecognized columns (`desk_owner`, `internal_blotter_ref`, etc.) are logged as ignored with fuzzy suggestions.
4. **Column-Level Rate Unit Inference Rule:** An `O(1)`-memory pre-scan inspects each rate/yield/spread column once:
   - Explicit cell suffixes (`7.25%` -> `0.0725`, `725bp` -> `0.0725`) always override per cell.
   - If all unsuffixed numeric cells satisfy `|x| <= 0.30`, the column is inferred as `decimal`; otherwise `percent` (divided by `100` using exact `Decimal`). Weak evidence (`max in [0.20, 0.30]`) emits a warning in `IngestionReport.column_units`. CLI `--rate-unit` overrides auto-detection.
5. **Dates & Number Formats:** Parses ISO `YYYY-MM-DD`, `DD-MM-YYYY`, `DD/MM/YYYY`, month names, and Excel serials (`--dayfirst` default for ambiguous slash dates). Handles US/Indian thousands commas (`1,00,000`), `1.5 crore` / `50 lakh`, and European decimal commas when the column lacks thousands grouping.
6. **Quarantine & Default Audit:** Rows violating dates (`maturity_date <= issue_date`), `coupon_rate` bounds (`[0, 0.5]`), missing required identifiers, or unparseable cells are quarantined with explicit row numbers and reasons without aborting the batch; applied preset defaults are recorded in `defaults_applied`.

**Example Messy Input (`data/sample/messy/bonds_chaos.csv`):**

```csv
Cpn,Mat_Dt,Security_ID,desk_owner,Basis,Pay_Freq,Iss_Dt,Par_Value,BDC,Holiday_Cal,EOM
7.1300%,04/12/2028,BOND-00000,DESK_0,30/360_US,semi-annual,29/02/2024,100.0,Following,IN_NSE,true
```

Mapped to canonical `TermSheet(bond_id="BOND-00000", issue_date=2024-02-29, maturity_date=2028-12-04, coupon_rate=0.0713, frequency=2, day_count="30/360_US", business_day_convention="Following", calendar="IN_NSE", end_of_month=True)`, while `desk_owner` is dropped cleanly as an unmapped audit entry.

---

## 7. Correctness Evidence

- **QuantLib 1.44 Differential Parity (`tests/parity/test_quantlib_parity.py`):** Across **2,000 seeded bonds** spanning 7 conventions (`ACT/365F`, `ACT/360`, `30/360_US`, `30/360_US_SIA`, `30E/360`, `ACT/ACT_ICMA`, `ACT/ACT_ISDA`), 3 calendars (`WeekendsOnly` 667, `IN_NSE` 667, `US_SIFMA` 666), `eom` True (1,000) & False (1,000), day 29/30/31 maturities (903), Feb 28/29 maturities (208), last-40-day settlements (304), on-coupon settlements (282), front/back short & long stubs (384), and zero-coupon bonds (200) in [`benchmarks/parity_report.json`](benchmarks/parity_report.json):
  - `max_clean_abs_error`: **`2.501e-12`** (limit `1e-8`)
  - `max_accrued_abs_error`: **`1.243e-14`** (limit `1e-8`)
  - `max_ytm_abs_error`: **`9.767e-14`** (limit `1e-10`)
- **50-Digit Decimal Oracle (`src/bondsmith/pricing/decimal_oracle.py`):** 500 random bonds across all 8 day counts (including `ACT/365L`), ex-coupon windows, step-up, amortising, and EOM rules agree within `< 1e-9` per 100 face value.
- **Multi-Backend Parity:** `scalar`, `numpy`, and `numba` agree within `< 1e-12` across 2,000 bonds and produce identical SHA-256 `output_sha256` hashes.
- **Holdout Generalization in CI (`evaluator.yml`):** Tests a fresh unseen seed (`BONDSMITH_HOLDOUT_SEED=987654`) and unseen schema folder (`data/holdout/unseen_schema.csv`).
- **Cross-Platform Determinism:** Bit-identical `output_sha256` (`7b5c3d226861cde1ec1f99d9dbaf1447ceac743d0acc8d665ca1f0440a0e87cc` on current `data/sample`) verified across Windows 11 host, Linux Docker (`--network=none`), and GitHub Actions `ubuntu-latest`.

| Invariant / Proof Category | Method | Evidence |
|---|---|---|
| Price monotone & convex, par at `coupon == yield`, ZCB duration = maturity, pull-to-par, `Price(YTM(P)) == P`, analytic Greeks vs central FD | Hypothesis + exact bounds | [`test_pricing_invariants.py`](tests/invariants/test_pricing_invariants.py) |
| Par instruments reprice to `100.00` (`< 1e-8`) across all 9 tenors × 4 interpolators × 3 day counts | Dated schedule bootstrap check | [`test_curve_invariants.py`](tests/invariants/test_curve_invariants.py) |
| QuantLib parity, Decimal oracle, 4-yr leap-cycle & period shift invariance, permutation invariance | Differential + metamorphic (`quick`/`full`) | [`test_quantlib_parity.py`](tests/parity/test_quantlib_parity.py), [`test_pricing_metamorphic.py`](tests/metamorphic/test_pricing_metamorphic.py) |
| Downward demand, clearing iff `Q >= issue`, pro-rata ties, linear exactness (`< 1e-6`), bid-splitting invariance | Analytical + Hypothesis + sample auction | [`test_demand.py`](tests/demand/test_demand.py) |
| Zero `NaN` / untyped `500` on fuzz payloads, corrupt files, `PYTHONHASHSEED` subprocess match, LF-only writers | Hypothesis API/ingest fuzz + subprocesses | [`test_api_v1.py`](tests/api/test_api_v1.py), [`test_subprocess_determinism.py`](tests/determinism/test_subprocess_determinism.py) |

Full mapping of every assertion: [`docs/TEST_MATRIX.md`](docs/TEST_MATRIX.md).

---

## 8. Performance

Numbers vary by CPU architecture, host thermal state, and Docker virtualization overhead. Headline metrics separate end-to-end work (ingestion + schedule building + SoA packing) from warm computational kernels:

| Environment | Benchmark Tier | Backend | Median Throughput | Median Latency / Duration |
|---|---|---|---:|---:|
| **Windows Host (AMD64, 16c)** | **100k CSV File-to-Price** (ingest + cold sched + risk) | `numba` | **13,889 bonds/s** | `7.20 s` (`5.08 s` CSV ingest) |
| **Windows Host (AMD64, 16c)** | **Cold E2E `100k` Regular Fast Path** | `numba` | **46,872 bonds/s** | `2.13 s` (`1.12x` vs scalar) |
| **Windows Host (AMD64, 16c)** | **Cold E2E `100k` Heterogeneous** | `numba` | **6,006 bonds/s** | `16.65 s` |
| **Linux Docker (`x86_64`)** | **Cold E2E `10k` Heterogeneous** | `numba` | **8,898 bonds/s** | `1.12 s` |
| **Linux Docker (`x86_64`)** | **Warm Kernel `10k` Price / Risk / YTM** | `numba` | **4.82M / 4.64M / 501.6k bonds/s** | `10.2x` / `23.5x` / `7.6x` vs scalar |
| **Windows Host (AMD64, 16c)** | **Warm Kernel `1M` Price / Risk / YTM** | `numba` | **3.90M / 3.63M / 425.3k bonds/s** | `256.4 ms` / `275.5 ms` / `2.35 s` |
| **Windows Host (AMD64, 16c)** | **Single-Bond Cached Latency (p50 / p99)** | `scalar` vs `numba` | — | `7.20 / 12.30 µs` vs `23.30 / 80.11 µs` |
| **Windows Host (AMD64, 16c)** | **Numba Empty-Cache Cold JIT Compile** | `numba` | — | `2.65 s` (pre-warmed in Docker) |

Full tables (`1k`–`1M`), YTM Newton iteration telemetry (`4.82` mean iters, `0%` Brent fallback on 10k sample), peak traced memory (`27.4 MB` @ 10k, `274.3 MB` @ 100k), `cProfile` hotspots, and CI benchmark artifacts (`ci-benchmarks-100k` on `ci.yml`): [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md) and [`docs/RUN_TIMES.md`](docs/RUN_TIMES.md).

---

## 9. CLI & HTTP API

### CLI Commands (`bondsmith --help`)

```bash
uv run bondsmith run --input data/sample --out ./out
uv run bondsmith price data/sample/term_sheets/01_in_gsec_10y.yaml --yield 7.15 --settle 2026-12-08
uv run bondsmith yield data/sample/term_sheets/04_us_tsy_5y.json --clean-price 99.25 --settle 2026-12-08
uv run bondsmith cashflows data/sample/term_sheets/05_eurobond_stepup.json --settle 2026-12-08
uv run bondsmith ingest data/sample/messy/bonds_chaos.csv --report ./out/ingestion_report.json
uv run bondsmith demand data/sample/bidbook.csv --issue-size 50000 --term-sheet data/sample/term_sheets/01_in_gsec_10y.yaml
uv run bondsmith scenario data/sample/universe_1k.csv --shock steepener
uv run bondsmith simulate --n 1000 --seed 42 --out ./sim_out
uv run bondsmith bench --quick
uv run bondsmith serve --host 0.0.0.0 --port 8000
```

### FastAPI Endpoints (`/api/v1/*`)

Every validation/domain failure and unhandled `500` returns RFC 7807 `application/problem+json` (rejecting non-finite `NaN`/`Infinity` floats with `422` and scrubbing temp upload paths). OpenAPI schema at `/docs`.

| Method & Path | Purpose | Method & Path | Purpose |
|---|---|---|---|
| `GET /api/v1/health` | Engine version, git SHA, available backends | `POST /api/v1/ingest/preview` | Dry-run schema mapping, unit audit & quarantine |
| `GET /api/v1/version` | Version, Python/NumPy/Numba build metadata | `POST /api/v1/batch` | Multi-format upload ingestion + batch valuation |
| `GET /api/v1/presets` | Preset specs + preloaded UI sample bonds | `POST /api/v1/curve/bootstrap` | Par-curve bootstrap, interpolator & NSS fit |
| `GET /api/v1/conventions` | Registered day counts, BDCs & calendars | `POST /api/v1/zspread` | Z-spread & off-curve bond pricing |
| `POST /api/v1/price` | Price, accrued & Greeks from YTM or price | `POST /api/v1/scenario` | Parallel, twist, butterfly & spread shocks |
| `POST /api/v1/yield` | Yield & risk Greeks from clean/dirty price | `POST /api/v1/demand` | Clearing price/yield, allocation & elasticity |
| `POST /api/v1/risk` | Duration, convexity, DV01 & yield elasticity | `POST /api/v1/cashflows` | Full cash-flow schedule with settled flags |

**Single-bond pricing (`POST /api/v1/price`):**

```bash
curl -s -X POST http://localhost:8000/api/v1/price \
  -H "Content-Type: application/json" \
  -d '{"bond":{"bond_id":"IN10Y","issue_date":"2026-12-04","maturity_date":"2036-12-04","coupon_rate":0.073,"frequency":2,"preset":"IN_GSEC"},"settlement_date":"2026-12-08","ytm":0.0715}'
```

**Batch upload (`POST /api/v1/batch`):**

```bash
curl -s -X POST "http://localhost:8000/api/v1/batch?backend=numba" \
  -F "file=@data/sample/messy/bonds_chaos.csv"
```

---

## 10. Reproducibility & Pinning

- Python constrained to `>=3.11,<3.12`; all runtime, `test`, and `lint` packages `==` pinned in [`pyproject.toml`](pyproject.toml) and hash-locked in [`uv.lock`](uv.lock) (`uv lock --check`, `uv sync --frozen`).
- Both [`Dockerfile`](Dockerfile) base images (`python:3.11-slim` and `ghcr.io/astral-sh/uv:0.13.12`) are pinned by immutable `@sha256:...` digest, and every GitHub Actions `uses:` is pinned by 40-char commit SHA; verified automatically by [`scripts/check_pins.py`](scripts/check_pins.py).
- Verified completely offline in Docker via `docker run --rm --network=none bondsmith:test`. See [`docs/PINNING.md`](docs/PINNING.md) and [`docs/QUANTLIB_WHEELS.md`](docs/QUANTLIB_WHEELS.md).

---

## 11. Repository Map

```text
.
├── AGENTS.md                 # Project engineering & verification mandates
├── Dockerfile                # Multi-stage builder / test / runtime image (digest-pinned)
├── Makefile                  # make run, make serve, make test, make bench
├── README.md                 # Primary overview, quickstart, architecture, evidence
├── SUBMISSION.md             # Concise 8-section technical summary (<= 800 words)
├── pyproject.toml            # Strict == pinned deps, ruff, mypy, pytest config
├── uv.lock                   # Frozen lockfile for reproducible environments
├── .agents/                  # Local skill definitions (math, ingest, sim, test, UI, docs)
├── .github/                  # ci.yml (quality, docker, full-proof) & evaluator.yml
├── benchmarks/               # run_benchmarks.py, results.json, RESULTS.md, parity_report.json
├── data/
│   ├── holdout/              # Unseen schema holdout fixture for generalization testing
│   ├── reference/            # SOURCES.md citations + IN_NSE / US_SIFMA holiday CSVs
│   └── sample/               # 1,000-bond universe, term sheets, quotes, curve, bid book, messy/
├── docs/
│   ├── AI_AUDIT_LOG.md       # Logged AI bugs, diagnostics & regression tests
│   ├── CONVENTIONS.md        # Pricing formulas, QuantLib vs street diffs, plugin steps
│   ├── FREEZE.md             # Release tag & freeze checklist
│   ├── PINNING.md            # Image digests, action SHAs, locked dependency matrix
│   ├── QUANTLIB_WHEELS.md    # Multi-arch Linux x86_64/arm64 & Windows wheel check
│   ├── RUN_TIMES.md          # Build & stage timings across host, Docker, and CI
│   ├── TEST_MATRIX.md        # Full invariant-to-test matrix
│   └── screenshots/          # 6 UI PNGs rendered by the offline FastAPI app
├── scripts/                  # check_pins.py, check_container_layout.py, wordcount.py
├── src/bondsmith/            # Application packages (domain, ingest, conventions, schedule, pricing, curves, demand, scenarios, sim, api, web)
└── tests/                    # unit, invariants, parity, metamorphic, adversarial, demand, scenario, determinism, api, generalization
```

---

## 12. Known Limitations & Convention Choices

- **QuantLib Periodic Discounting vs Simple Street Formula:** Bondsmith implements QuantLib's sequential DCF period discounting ($\Delta t_k = \text{DCF}(a_k, p_k) - \text{DCF}(a_k, d_{k-1})$). This matches regular-period ICMA/SIA bonds identically and differs intentionally from simplified street exponents on irregular stubs and holiday-shifted dates (documented in [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md)).
- **`ACT/365L` Excluded from QuantLib Parity:** QuantLib `1.44` lacks an exact equivalent to ISDA 2006 §4.16(d) frequency-dependent leap-year rules (`ActualActual.AFB` checks Feb 29 membership without inspecting coupon frequency). `ACT/365L` is verified against worked examples and the 50-digit `Decimal` oracle instead.
- **Partial Primary Source Availability:** SEBI circular PDF `CIR/IMD/DF-1/122/2016` returned HTTP 404 during verification and RBI FAQ Q26 embeds its T-Bill algebraic formula as an image; such items are explicitly flagged `UNVERIFIED` in [`data/reference/SOURCES.md`](data/reference/SOURCES.md).
- **Callable/Puttable Schedules:** `TermSheet` validates and preserves `call_schedule` and `put_schedule` exercise schedules in ingestion and JSON models, while a dedicated Yield-to-Worst / OAS tree solver is outside scope and flagged for future extension.

---

## 13. AI Usage

This project was developed using **Google Antigravity (`Gemini 4 Hydrogen High`)** for implementation and test generation, with **Claude** used for independent quantitative review and adversarial verification. Every AI-generated defect uncovered by tests, CI runs, or manual inspection—including column unit errors, Docker digest typos, QuantLib discounting edge cases, demand elasticity window distortion, and `NaN` HTTP 500 handling—is recorded with its root cause, fix, and regression guard in [`docs/AI_AUDIT_LOG.md`](docs/AI_AUDIT_LOG.md).
