---
name: invariant-testing
description: Builds the Bondsmith test suite — QuantLib parity (differential) tests, property-based and metamorphic tests with Hypothesis, Decimal-oracle cross-checks, edge cases, adversarial/fuzz inputs and the determinism check. Use when writing, extending or reviewing anything in tests/.
---

# Invariant & Correctness Testing

## Goal
35% of the marks are "Correctness & System Invariants". Prove correctness with evidence a reviewer can rerun, not claims.

## Test layers (folders under tests/)
1. `tests/unit/` — every day-count class, schedule rule and formula on hand-checked examples (cite the source example, e.g. ISDA/ICMA worked examples).
2. `tests/parity/` — **differential testing vs QuantLib** (dev dependency only). Generate ≥ 2,000 random bonds with Hypothesis (seeded): random issue/maturity (1–40y), coupon 0–15%, freq {1,2,4,12}, day count, BDC, settlement date. Assert |clean_bondsmith − clean_quantlib| < 1e-8 per 100, same for accrued and YTM (1e-10). Report the max abs error found in a JSON file that the benchmarks section reads.
3. `tests/invariants/` — property-based (Hypothesis) invariants:
   - Price strictly decreasing in yield; price convex in yield.
   - Coupon == yield and settlement on a coupon date → clean price == par.
   - Accrued interest == 0 on a coupon date; 0 ≤ accrued < one coupon (except ex-period, where it is ≤ 0).
   - Sum of undiscounted cash flows == face + Σ coupons.
   - Price(YTM(price)) == price (round-trip) within 1e-10.
   - Linearity: pricing k × face gives k × price.
   - Analytic DV01/duration/convexity agree with 1bp finite differences.
   - Zero-coupon bond: Mac duration == time to maturity.
   - Pull-to-par: as settlement → maturity, clean price → 100.
4. `tests/metamorphic/` — relations that need no oracle: shifting all dates by whole coupon periods leaves the price unchanged, permuting the input batch order leaves each result unchanged, the float64 fast path agrees with the Decimal oracle within 1e-9.
5. `tests/edge/` — leap years (Feb 29 issue/maturity), end-of-month rule, 30/360 day-31 rules, short and long stubs, settlement == issue date, settlement == maturity − 1 day, zero coupon, negative yields, yield → very large, very deep discount (YTM convergence), holiday on maturity date.
6. `tests/adversarial/` — malformed term sheets (maturity before issue, freq = 0, coupon < 0, unknown convention, NaN/inf, wrong types, huge batches) must raise typed errors, never crash or return NaN. Use Hypothesis to fuzz the pydantic input models.
7. `tests/determinism/` — price the full sample twice in separate processes; SHA-256 of the outputs must match.
8. `tests/ingest/` — schema tolerance:
   - Round-trip: the clean universe written by the chaos generator in every format (CSV, TSV, `;` CSV, JSON, JSONL, YAML, XLSX) with aliased/shuffled/extra columns ingests back to identical canonical bonds and identical prices.
   - Extra unknown fields are dropped and listed in `ignored_fields`; missing optional fields get documented defaults; missing required fields → quarantined with reason.
   - Unit and format normalisation: `8.25%`, `8.25`, `0.0825`, `825bp` all give 0.0825; all date formats give the same date; Indian number formats parse.
   - Hypothesis fuzzing of headers and cell values: ingestion never raises an untyped exception and never returns NaN.
   - Empty file, header-only file, 1M-row file (streams within memory budget), duplicate bond IDs (reported).
9. `tests/api/` — every endpoint via FastAPI TestClient: happy path, validation errors (problem+json), oversized upload rejected, batch upload returns ingestion report; UI smoke test (`/` and static assets return 200).
10. `tests/sim/` — simulator is deterministic (same seed → same file hashes); generated bonds all validate; curves are positive-definite where required and smooth.
11. `tests/scenario/` — duration+convexity approximation vs full revaluation error shrinks as shock size shrinks (second-order behaviour); ±0 bp shock gives zero P&L.
12. `tests/demand/` — demand is non-increasing in price; clearing yield exists iff total bids ≥ issue size; elasticity sign is negative.

## Instructions
- Fixed Hypothesis profile: `derandomize=True`, seed recorded, `max_examples` set via env var (CI-fast vs full).
- `make test` runs everything with `pytest -q --cov=src --cov-report=term-missing`; target ≥ 90% line coverage.
- When a test exposes a bug in AI-generated code, add an entry to `docs/AI_AUDIT_LOG.md` and keep the failing case as a regression test (`@example(...)`).

## Constraints
- Never loosen a tolerance to make a test pass without writing down why in the test docstring.
- Never use expected values copied from the implementation itself.
