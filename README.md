# Bondsmith — High-Precision Bond Pricing Engine

Deterministic, high-throughput fixed-income pricing engine for market data, complex term-sheet conventions, day-count fractions, cash-flow schedules, curves, and price elasticity of demand.

## Run in one command

```bash
make run
```

No-`make` Docker one-liner:

```bash
docker build --target test -t bondsmith:test . && docker run --rm bondsmith:test
```

- **Expected runtime:** `< 3 minutes` (CI gate enforced at `<= 170 s`).
- **Measured CI time:** Pending initial GitHub Actions `Evaluator Simulation` workflow run (`evaluator_run.log`).

To start the API and Web UI at `http://localhost:8000`:

```bash
make serve
```

## Evaluate on your own data

Point `make run` or Docker directly at any directory containing `.csv`, `.tsv`, `.json`, `.jsonl`, `.yaml`, `.yml`, or `.xlsx` files:

```bash
make run DATA=/path/to/folder
```

Or with plain Docker:

```bash
docker run --rm -v "<folder>:/data:ro" -v "<out>:/out" bondsmith:test run --input /data --out /out
```

When `--input` is provided, Bondsmith discovers every supported file in the folder, auto-detects format and record kind, ingests and prices all valid rows (quarantining invalid rows with explicit reasons), and writes `results.json`, `results.csv`, `ingestion_report.json`, and `output_hash.txt` (SHA-256) to `/out`. When `DATA` is omitted, it defaults to `data/sample`.

## Invariant → test file

| Invariant / Property | Test File | Layer | Status |
|---|---|---|---|
| QuantLib differential parity (`\|clean_diff\| < 1e-8`, `\|accrued_diff\| < 1e-8`, `\|ytm_diff\| < 1e-10`) | `tests/parity/test_quantlib_available.py` (`test_quantlib_parity.py` in Phase 6) | `tests/parity/` | Oracle skip-guard active (Phase 1); full 2,000-bond suite in Phase 6 |
| Price strictly decreasing and convex in yield (`dP/dy < 0`, `d²P/dy² > 0`) | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Coupon == yield on coupon date ⇒ clean price == 100 | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Accrued interest == 0 on coupon date and `0 <= accrued < coupon` (ex-div `<= 0`) | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Sum of undiscounted cash flows == `face + sum(coupons)` | `tests/invariants/test_schedule_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| `Price(YTM(price)) == price` within `1e-10` | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Face-value linearity (`Price(k * face) == k * Price(face)`) | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Analytic duration, convexity, DV01 match 1bp central finite differences | `tests/invariants/test_risk_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Zero-coupon Macaulay duration == time to maturity; pull-to-par | `tests/invariants/test_pricing_invariants.py` | `tests/invariants/` | Planned Phase 3 / Phase 6 |
| Leap-year Feb 29, EOM, 30/360 day-31, short/long stubs, `settle == issue`, `settle == mat - 1d`, neg yields, holiday maturity | `tests/edge/test_bond_edge_cases.py` | `tests/edge/` | Planned Phase 3 / Phase 6 |
| Anti-overfitting unseen seed (`BONDSMITH_HOLDOUT_SEED`) & unseen schema holdout (`data/holdout/unseen_schema.csv`) | `tests/generalization/test_holdout_generalization.py` | `tests/generalization/` | Active (Phase 1 baseline; full pricing invariants added Phase 3–6) |
| Zero wall-clock (`date.today()` / `datetime.now()`) calls in `src/` | `tests/determinism/test_no_wallclock.py` | `tests/determinism/` | Active & Passing |

## Pinning & Reproducibility

See [`docs/PINNING.md`](docs/PINNING.md) and [`docs/QUANTLIB_WHEELS.md`](docs/QUANTLIB_WHEELS.md) for exact image digests, `==` dependency pins, and multi-architecture QuantLib wheel verification.
