# AI Assistance Audit Log

**Tools used:** Google Antigravity (Gemini 4 Hydrogen High).

Record every real case where AI-generated code was wrong, as it happens. Do not invent entries.

---

## Entry 1 — Malformed 71-char `uv` SHA-256 digest in `Dockerfile` and `docs/PINNING.md`
- **Date/time:** 2026-12-04 15:24 IST
- **File / function:** `Dockerfile` (`COPY --from=ghcr.io/astral-sh/uv:...`) and `docs/PINNING.md`
- **What the AI generated:** `ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb` (71 hex chars, duplicating `96583cc`), alongside `# syntax=docker/dockerfile:1`.
- **How it was caught:** Evaluator Simulation CI (`evaluator-run` and `plain-docker-oneliner` jobs) failed in ~9 s on `docker build` with an invalid reference error; verified against the GHCR manifest digest.
- **Root cause:** LLM transcription error when reproducing a 64-char opaque SHA-256 hash (`96583cc` duplicated), combined with no automated validator checking digest lengths or unpinned `# syntax=` / `uses:` references before pushing.
- **Fix:** Replaced with the exact 64-char digest `sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb`, deleted `# syntax=docker/dockerfile:1`, pinned all GitHub Actions `uses:` to 40-char commit SHAs (`node24` releases), and added `scripts/check_pins.py` as the first step in CI and evaluator workflows.
- **Regression test added:** `tests/unit/test_check_pins.py::test_repo_pins_valid` and `tests/unit/test_check_pins.py::test_check_pins_rejects_bad_digest_length`
- **Commit:** Introduced in `29f92d6`; fixed in `7e8f488`

---

## Entry 2 — `test_repo_pins_valid` assumed full repo layout inside container
- **Date/time:** 2026-12-04 15:32 IST
- **File / function:** `tests/unit/test_check_pins.py::test_repo_pins_valid`
- **What the AI generated:** An unconditional repo-root pin check expecting `Dockerfile` and `.github/workflows/` at `Path(__file__).resolve().parents[2]`.
- **How it was caught:** Evaluator Simulation CI run `47311101669` (`evaluator-run` exit 2, `plain-docker-oneliner` exit 1 at ~50 s) failed inside the `bondsmith:test` container with `Missing Dockerfile at /app/Dockerfile`; reproduced by inspecting the `Dockerfile` `COPY` instructions.
- **Root cause:** The test assumed full Git repository files (`Dockerfile`, `.github/workflows/`) exist inside the test container, whereas the `test` stage intentionally copies only `src/`, `tests/`, `benchmarks/`, `data/`, `docs/`, `scripts/`, `Makefile`, `README.md`, `pyproject.toml`, and `uv.lock`. Local `pytest` passed only because it ran from the full workspace.
- **Fix:** Updated `test_repo_pins_valid` to call `pytest.skip(...)` when `Dockerfile` or `.github/workflows` is absent (keeping `test_check_pins_rejects_bad_digest_length` unconditional via `tmp_path`), without copying `Dockerfile` or `.github` into the image. Added `scripts/check_container_layout.py` and a CI step that runs quick `pytest` from a temporary directory containing only `Dockerfile`-copied paths.
- **Regression test / guard added:** `scripts/check_container_layout.py` (enforced in `.github/workflows/ci.yml`) and `tests/unit/test_check_pins.py::test_repo_pins_valid`
- **Commit:** Introduced in `7e8f488`; fixed in `7623000`

---

## Entry 3 — `is_blank("None")` swallowed `"None"` as BDC `Unadjusted` and frequency `0`
- **Date/time:** 2026-12-04 15:52 IST
- **File / function:** `src/bondsmith/ingest/normalise.py::normalise_bdc`, `normalise_frequency`, and `src/bondsmith/ingest/validator.py::_normalise_canonical_fields`
- **What the AI generated:** `normalise_bdc` and `normalise_frequency` called `if is_blank(value): return None` (where `is_blank` treats `"none"` as missing) before looking up `_BDC_MAP["none"] = "Unadjusted"` and `_FREQ_MAP["none"] = 0`, and `validator.py` also skipped `"none"` via `is_blank`.
- **How it was caught:** `tests/unit/test_normalisers.py::test_normalise_enums_and_tenor` failed with `AssertionError: assert None == 'Unadjusted'` for `normalise_bdc("None")`.
- **Root cause:** Over-eager sentinel handling in `is_blank` shadowed valid fixed-income domain tokens (`"None"` means unadjusted business-day convention and zero-coupon frequency).
- **Fix:** Checked `_BDC_MAP` and `_FREQ_MAP` prior to `is_blank` in `normalise.py`, and exempted `business_day_convention` and `frequency` from the `"none"` branch of `is_blank` in `validator.py`.
- **Regression test added:** `tests/unit/test_normalisers.py::test_normalise_enums_and_tenor` (`normalise_bdc("None")`, `normalise_frequency("None")`) and `tests/ingest/test_ingestion_pipeline.py::test_ingest_all_supported_formats` (`BDC1` row with `business_day_convention=None`).
- **Commit:** `f390969`

---

## Entry 4 — Decimal-comma `"7,50"` parsed as `750%`, misleading conversion log, and missing coupon upper bound
- **Date/time:** 2026-12-04 16:08 IST
- **File / function:** `src/bondsmith/ingest/normalise.py::normalise_number`, `normalise_rate`, and `src/bondsmith/domain/models.py::TermSheet`
- **What the AI generated:** `normalise_number` unconditionally stripped `,`, turning `"7,50"` into `750.0`; `normalise_rate` then divided by `100` to `7.5` (750%) and accepted it without an upper coupon sanity bound, while logging `"7,50' -> 7.5"` (unverified against real financial bounds).
- **How it was caught:** Manual review of Phase 2 on real test inputs (not caught by automated tests).
- **Root cause:** Stripping all commas assumes US/Indian thousands grouping (`1,000`, `1,00,000`) and fails on European decimal-comma inputs (`7,50`), while `TermSheet` lacked a `[0, 0.5]` `coupon_rate` sanity bound.
- **Fix:** Added column-level thousands-grouping detection (`ColumnScanStats`) so `"7,50"` parses as `7.50` (`0.075`) only when the column has no thousands-grouped values (otherwise quarantined as ambiguous), generated conversion logs strictly from the final stored value, and enforced `coupon_rate in [0.0, 0.5]` with exact quarantine reason `"coupon_rate out of bounds"`.
- **Regression test added:** `tests/ingest/test_ingestion_pipeline.py::test_decimal_comma_and_out_of_bounds_coupon`
- **Commit:** Fixed in the Phase 2 manual-review follow-up commit

---

## Entry 5 — Per-value rate unit inference misclassified mixed numeric columns (`[1.5, 1, 0.9, 0.5]`)
- **Date/time:** 2026-12-04 16:08 IST
- **File / function:** `src/bondsmith/ingest/normalise.py::normalise_rate` and `src/bondsmith/ingest/pipeline.py`
- **What the AI generated:** `normalise_rate` decided percent vs decimal independently per cell using `abs(num) > 1.0`, so in one column `1.5` became `0.015` (1.5%) while `1`, `0.9`, and `0.5` stayed `1.0` (100%), `0.9` (90%), and `0.5` (50%).
- **How it was caught:** Manual review of Phase 2 on mixed-rate columns (not caught by automated tests).
- **Root cause:** Row-wise unit heuristics break whenever a percent-quoted column contains values `<= 1.0` (e.g., `0.5%`, `0.9%`, `1.0%`) alongside values `> 1.0`.
- **Fix:** Added streaming `O(1)`-memory `ColumnScanStats` pass in `pipeline.py` that infers the rate/yield/spread unit once per column (`decimal` iff all unsuffixed numeric values `<= 0.30`, else `percent`/`bps`; explicit `%`/`bp` suffixes override per cell; `--rate-unit` overrides column-wide), records `column_units` and evidence in `IngestionReport`, and warns when evidence is weak (`max in [0.20, 0.30]`).
- **Regression test added:** `tests/ingest/test_ingestion_pipeline.py::test_column_level_rate_unit_inference_coupons_yields_spreads` and `tests/ingest/test_ingestion_pipeline.py::test_coupon_representation_invariance_across_units`
- **Commit:** Fixed in the Phase 2 manual-review follow-up commit
