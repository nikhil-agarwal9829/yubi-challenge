# AI Assistance Audit Log

**Tools used:** Google Antigravity (`Gemini 4 Hydrogen High`) for implementation/testing; Claude for independent quantitative and architectural review.

## Summary Table

| Entry | Defect Summary | Caught By | Fixed In |
|---:|---|---|---|
| 1 | Malformed 71-char `uv` SHA-256 digest in `Dockerfile` | CI (`evaluator.yml`) | `7e8f488` |
| 2 | `test_repo_pins_valid` assumed repo root files inside container | CI (`evaluator.yml`) | `7623000` |
| 3 | `is_blank("None")` shadowed `Unadjusted` BDC & zero-coupon freq | Unit test | `f390969` |
| 4 | Decimal-comma `"7,50"` parsed as `750%`, missing coupon cap | Manual review | `37887fd` |
| 5 | Per-cell rate unit inference misclassified `[1.5, 1, 0.9, 0.5]` | Manual review | `37887fd` |
| 6 | Combined `term_sheet+quote` quarantined unquoted valid bonds | Integration test | `69a544b` |
| 7 | Accrued/CF filter used `accrual_end` instead of `payment_date` | QuantLib parity test | `69a544b` |
| 8 | YTM Brent fallback overflowed `float64` at `-0.99 * f` | QuantLib parity test | `69a544b` |
| 9 | First-period discounting violated `30/360` day-31 additivity | QuantLib parity test | `69a544b` |
| 10 | Holiday-shifted coupon discounting & signed `30/360` Decimal sign | QuantLib parity test | `69a544b` |
| 11 | Holiday maturity settlement accrued & Feb-clamped stub false-positive | Extended QuantLib parity | `de7d38d` |
| 12 | Par-curve bootstrap used idealised fractions instead of real schedules | Manual Phase 4 review | `56077ec` |
| 13 | Simulator, chaos & runner writers emitted CRLF on Windows | Manual cross-OS review | `56077ec` |
| 14 | Demand elasticity used count brackets, log-log tail & mismatched bond | Manual Phase 5 review | `1eaf1d2` |
| 15 | Decimal `ACT/ACT_ICMA` lacked notional sub-period splitting | 500-bond Decimal check | `b03ab73` |
| 16 | Invalid fallback `instrument_type` strings (`"fixed_bond"`, `"ust"`) | Live server logs (422) | `0453f4f` |
| 17 | Alpine reactive `Proxy` broke Chart.js canvases & schema bindings | Live browser + screenshot review | `0453f4f` |
| 18 | `NaN`/`Infinity` API payloads returned HTTP 500 & quick parity overwrite | Phase 8 review + screenshots | `d2dc1bd` |
| 19 | Term-sheet-only folder priced 0 bonds ("Unable to resolve settlement date") | Manual review | Final review fix |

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
- **Commit:** `37887fd` (Phase 2 review fix)

---

## Entry 5 — Per-value rate unit inference misclassified mixed numeric columns (`[1.5, 1, 0.9, 0.5]`)
- **Date/time:** 2026-12-04 16:08 IST
- **File / function:** `src/bondsmith/ingest/normalise.py::normalise_rate` and `src/bondsmith/ingest/pipeline.py`
- **What the AI generated:** `normalise_rate` decided percent vs decimal independently per cell using `abs(num) > 1.0`, so in one column `1.5` became `0.015` (1.5%) while `1`, `0.9`, and `0.5` stayed `1.0` (100%), `0.9` (90%), and `0.5` (50%).
- **How it was caught:** Manual review of Phase 2 on mixed-rate columns (not caught by automated tests).
- **Root cause:** Row-wise unit heuristics break whenever a percent-quoted column contains values `<= 1.0` (e.g., `0.5%`, `0.9%`, `1.0%`) alongside values `> 1.0`.
- **Fix:** Added streaming `O(1)`-memory `ColumnScanStats` pass in `pipeline.py` that infers the rate/yield/spread unit once per column (`decimal` iff all unsuffixed numeric values `<= 0.30`, else `percent`/`bps`; explicit `%`/`bp` suffixes override per cell; `--rate-unit` overrides column-wide), records `column_units` and evidence in `IngestionReport`, and warns when evidence is weak (`max in [0.20, 0.30]`).
- **Regression test added:** `tests/ingest/test_ingestion_pipeline.py::test_column_level_rate_unit_inference_coupons_yields_spreads` and `tests/ingest/test_ingestion_pipeline.py::test_coupon_representation_invariance_across_units`
- **Commit:** `37887fd`

---

## Entry 6 — Combined `term_sheet+quote` ingestion quarantined unquoted bonds
- **Date/time:** 2026-12-04 16:38 IST
- **File / function:** `src/bondsmith/ingest/validator.py::validate_and_build_row`
- **What the AI generated:** When `record_kind == TERM_SHEET_AND_QUOTE`, `validate_and_build_row` unconditionally called `Quote.model_validate(qt_data)` even when all quote fields (`clean_price`, `dirty_price`, `yield_rate`, `spread_bps`) were blank, quarantining the entire row including its valid `TermSheet`.
- **How it was caught:** `tests/unit/test_conventions_and_pricing.py::test_decimal_oracle_agreement_and_cli_commands` ran `bondsmith run` on `data/sample/bonds_sample.csv` (6 bonds, 2 intentionally unquoted to test `config.yaml` fallback yield) and got `4` priced bonds instead of `6`.
- **Root cause:** Treated blank quote cells in a combined term-sheet-and-quote file as invalid quote records instead of optional unquoted bonds.
- **Fix:** Only construct a `Quote` in `TERM_SHEET_AND_QUOTE` mode when at least one quote value (`clean_price`, `dirty_price`, `yield_rate`, `spread_bps`) is present; pure `QUOTE` files still quarantine blank quote rows.
- **Regression test added:** `tests/unit/test_conventions_and_pricing.py::test_decimal_oracle_agreement_and_cli_commands` (`bonds_sample.csv` 6-bond run)
- **Commit:** `69a544b` (fixed before Phase 3 commit)

---

## Entry 7 — Accrued interest & cash-flow filter used `accrual_end` instead of `payment_date` on holiday-shifted coupons
- **Date/time:** 2026-12-04 16:40 IST
- **File / function:** `src/bondsmith/pricing/scalar.py::compute_accrued_interest`, `extract_remaining_cashflows_and_times`, and `src/bondsmith/pricing/decimal_oracle.py`
- **What the AI generated:** Period lookup checked `cf.accrual_start <= settlement_date < cf.accrual_end` and dropped coupons with `cf.accrual_end <= settlement_date`.
- **How it was caught:** QuantLib parity test failed on `QL-0017` (`30/360_US_SIA`, `freq=4`, `Following`, `clean_err=0.0004569`) where the unadjusted coupon date `2025-04-13` (Sunday) rolled to `payment_date = 2025-04-14` (Monday) and `settlement_date = 2025-04-13`.
- **Root cause:** Confused unadjusted accrual end date with adjusted cash payment date: under `Following`, a buyer settling on the unadjusted holiday coupon date still receives the rolled Monday payment and owes full accrued interest (`2.4325`), whereas under `Preceding` (`payment_date = 2025-04-11`) the coupon was already paid (`accrued = 0.0`).
- **Fix:** Selected the first cash flow with `cf.payment_date > settlement_date` in `compute_accrued_interest` and `decimal_price_from_yield` (clamping `acc_end_eff = min(settlement_date, cf.accrual_end)`), and retained all remaining coupons with `cf.payment_date > settlement_date`.
- **Regression test added:** `tests/edge/test_bond_edge_cases.py::test_holiday_rolled_coupon_settlement_accrued` and `tests/parity/test_quantlib_parity.py`
- **Commit:** `69a544b` (fixed before Phase 3 commit)

---

## Entry 8 — YTM Brent fallback overflowed `float64` at `-0.99 * f` on long-dated monthly bonds
- **Date/time:** 2026-12-04 16:43 IST
- **File / function:** `src/bondsmith/pricing/ytm.py::solve_ytm_from_times`
- **What the AI generated:** Unsafeguarded Newton broke to Brent at fixed `lo = -0.99 * eff_freq` (`base = 0.01`); on a long-dated monthly bond (`eff_freq = 12`, `t ~ 25y`), `0.01 ** (-300)` exceeded IEEE 754 `float64` max (`~1.8e308`), raising `OverflowError`.
- **How it was caught:** QuantLib parity test `tests/parity/test_quantlib_parity.py::test_quantlib_parity_seeded_universe` raised `OverflowError: (34, 'Result too large')`.
- **Root cause:** Naive Newton overshot the negative-yield boundary on a steep long-duration bond, and Brent evaluated a fixed `-0.99 * f` bracket endpoint without checking `f * t * log(1 + y/f) <= 700`.
- **Fix:** Added safeguarded Newton (tracking monotone bracket `[lo, hi]` with bisection fallback when Newton steps outside) and computed an overflow-safe lower bound `lo_hard` with progressive bracket expansion via `math.exp(-eff_freq * t * math.log(base))`.
- **Regression test added:** `tests/parity/test_quantlib_parity.py::test_quantlib_parity_seeded_universe`
- **Commit:** `69a544b` (fixed before Phase 3 commit)

---

## Entry 9 — First-period discounting on day-31 settlement violated `30/360` period additivity
- **Date/time:** 2026-12-04 16:45 IST
- **File / function:** `src/bondsmith/pricing/scalar.py::extract_remaining_cashflows_and_times` and `src/bondsmith/pricing/decimal_oracle.py`
- **What the AI generated:** Computed first-period remaining time directly as `DCF(settlement_date, payment_date)` for all conventions; on `30/360_US` with `settlement_date = 2047-12-31` and `payment_date = 2048-03-15`, `DCF(Dec 31, Mar 15) = 75/360` even though `DCF(Dec 15, Dec 31) = 16/360` (`16 + 75 = 91 != 90`).
- **How it was caught:** QuantLib parity test failed on `QL-0044` (`30/360_US`, `freq=4`, `clean_err=0.024598`, ~1 day of interest).
- **Root cause:** `30/360` is non-additive across day 31; QuantLib's `CashFlows::npv` / street-convention `w` defines remaining first-period time as `DCF(accrual_start, payment_date) - DCF(accrual_start, settlement_date)` (`90/360 - 16/360 = 74/360`), preserving `accrued_fraction + remaining_fraction == 1` of the coupon period.
- **Fix:** For the first unpaid coupon when `cf.accrual_start < settlement_date`, compute `dt = DCF(cf.accrual_start, cf.payment_date) - DCF(cf.accrual_start, min(settlement_date, cf.accrual_end))`.
- **Regression test added:** `tests/edge/test_bond_edge_cases.py::test_thirty_360_day31_settlement_period_additivity` and `tests/parity/test_quantlib_parity.py`
- **Commit:** `69a544b` (fixed before Phase 3 commit)


---

## Entry 10 — Holiday-shifted coupon discounting and signed `30/360` reversal in Decimal oracle
- **Date/time:** 2026-12-04 17:05 IST
- **File / function:** `src/bondsmith/pricing/scalar.py::extract_remaining_cashflows_and_times` and `src/bondsmith/pricing/decimal_oracle.py::_decimal_dcf`
- **What the AI generated:** Applied the `DCF(accrual_start, payment_date) - DCF(accrual_start, prev_d)` rule only to the first period while clamping `prev_d` to `cf.accrual_end`, and negated `_decimal_dcf` whenever `start > end` even for `30/360` conventions.
- **How it was caught:** QuantLib parity testing exposed three failures across 2,000 seeded bonds: `QL-0094` (where `Following`/`ModifiedFollowing` shifted a Sunday `Feb 28` coupon to `Feb 29 > next accrual_start`), `QL-0381` (where settlement fell between `accrual_end = Saturday` and `payment_date = Monday`), and `QL-0807` (where `Preceding` shifted `1st`-of-month payment to the `31st` of the prior month).
- **Root cause:** QuantLib's `CashFlows::npv` evaluates every `Coupon`'s time increment relative to its unadjusted `accrual_start` via `DCF(accrual_start, payment_date) - DCF(accrual_start, prev_d)` without clamping `prev_d` to `accrual_end` (only `accrued_interest` stops accruing at `accrual_end`), and `Thirty360` applies its day-31 rules directly on `(start, end)` rather than negating `day_count(end, start)`.
- **Fix:** Removed the first-period-only and `min(prev_d, cf.accrual_end)` restrictions on PV discounting in both `scalar.py` and `decimal_oracle.py`, and moved the `30/360` branch ahead of `if start > end:` in `_decimal_dcf`.
- **Regression test added:** `tests/edge/test_bond_edge_cases.py::test_holiday_shifted_discounting_and_decimal_parity` and `tests/parity/test_quantlib_parity.py::test_quantlib_parity_seeded_universe` (all 2,000 bonds passing in `full` profile)
- **Commit:** `69a544b` (fixed before Phase 3 commit)


---

## Entry 11 — Settlement on holiday maturity date & Feb-clamped non-EOM regular period stub misclassification
- **Date/time:** 2026-12-04 17:15 IST
- **File / function:**
  - `src/bondsmith/pricing/scalar.py::compute_accrued_interest` and `src/bondsmith/pricing/decimal_oracle.py::decimal_price_from_yield`
  - `src/bondsmith/schedule/stubs.py::generate_coupon_periods`
- **What the AI generated:**
  1. Early exit `settlement_date >= bond.maturity_date` returned `0.0` accrued interest even when BDC `Following` pushed `final_payment_date` beyond `maturity_date` (e.g., Saturday maturity paid Monday, settled on Saturday).
  2. `generate_coupon_periods` detected stubs on every period via forward check `add_months(p_start, step_months) != p_end`; on a backward-generated bond with day `29`/`30`/`31` and `eom=False`, stepping backward from `2029-05-29` clamped Feb to `2029-02-28`, then `add_months(2029-02-28, +3)` yielded `2029-05-28 != 2029-05-29`, misclassifying the regular final period as a back stub with a shortened `ACT/ACT_ICMA` reference period (`2.69396739` instead of `2.665`).
- **How it was caught:** Extending `tests/parity/test_quantlib_parity.py` per Phase 3 review to cover maturities `29/30/31` + `Feb 28/29`, settlements in the last 40 days, `IN_NSE`/`US_SIFMA`, stubs, and zero-coupon bonds failed immediately on `QL-0113` (`settle == maturity_date < payment_date`) and `QL-0355` (`mat=2029-05-29`, `freq=4`, `eom=False`, `ACT/ACT_ICMA`).
- **Root cause:** (1) Accrued cutoff checked unadjusted `maturity_date` instead of schedule `payment_date`; (2) stub detection checked forward day-addition against backward-stepped dates, conflating month-length clamping in February with a genuine stub.
- **Fix:** (1) Removed `settlement_date >= bond.maturity_date` early exit in `compute_accrued_interest` and `decimal_price_from_yield` (relying on `cf.payment_date > settlement_date`); (2) checked front stubs backward (`add_months(p_end, -step_months) != p_start`) and only checked back stubs when `direction == "forward"` or `penultimate_coupon_date is not None`.
- **Regression test added:** `tests/edge/test_bond_edge_cases.py` and `tests/parity/test_quantlib_parity.py::test_quantlib_parity_seeded_universe`
- **Commit:** `de7d38d` (Phase 3 review commit)


---

## Entry 12 — Par-curve bootstrap used idealised year fractions instead of real dated schedules
- **Date/time:** 2026-12-04 18:12 IST
- **File / function:** `src/bondsmith/curves/bootstrap.py::bootstrap_curve` and `src/bondsmith/sim/nss_base.py::sample_base_curve`
- **What the AI generated:** `bootstrap_curve` bypassed `par_yield` whenever `discount_factor`/`zero_rate` columns were also present in an ingested curve CSV (`data/sample/curve_par.csv`), and priced par instruments on idealised regular fractions (`0.5, 1.0, ...`) rather than canonical `TermSheet` schedules.
- **How it was caught:** Caught by manual Phase 4 review: bootstrapping `data/sample/curve_par.csv` and repricing a semi-annual par `TermSheet` via `price_off_curve` produced `clean - 100 = -0.00005` (`2Y`), `+0.0011` (`10Y`), and `+0.0024` (`20Y`).
- **Root cause:** (1) `sample_par_curve_points` stored continuous NSS `par_yield`/`discount_factor` values that disagreed with discrete piecewise curve interpolation between knots, and `bootstrap_curve` trusted `discount_factor` ahead of `par_yield`; (2) `par_coupon_schedule_times` ignored actual calendar coupon dates and day-count fractions (`ACT/365F` leap years, calendar shifts).
- **Fix:** Constructed canonical `TermSheet` par instruments inside `bootstrap_curve` (`_par_instrument_schedule`) evaluated via `extract_remaining_cashflows_and_times` using the curve's `(day_count, frequency, business_day_convention, calendar)`, prioritized `par_yield` when `prefer_par=True` (default), and harmonized `sample_base_curve` / `data/sample/curve_par.csv` to use the bootstrapped par convention (`30/360_US` semi-annual).
- **Regression test added:** `tests/invariants/test_curve_invariants.py::test_par_bond_reprices_to_par_across_interpolators_and_tenors` (all 9 tenors × 4 interpolators × 3 day counts within `< 1e-8`)
- **Commit:** `56077ec` (Phase 4 review fix + Phase 5 commit)


---

## Entry 13 — File writers in simulator, chaos, and runner emitted CRLF on Windows
- **Date/time:** 2026-12-04 21:55 IST
- **File / function:** `src/bondsmith/sim/runner.py`, `src/bondsmith/sim/chaos.py`, `src/bondsmith/runner.py`, `src/bondsmith/output.py`
- **What the AI generated:** CSV writers used Python's `csv.DictWriter` default `lineterminator="\r\n"` with `newline=""`, and text writers called `Path.write_text(..., encoding="utf-8")` without `newline="\n"`, producing `\r\n` on Windows (`data/sample/curve_par.csv`, `quotes.csv`, YAML/JSON chaos files, `output_hash.txt`, `results.csv`).
- **How it was caught:** Caught during Phase 4/5 cross-platform review when `git add` on Windows emitted `"CRLF will be replaced by LF"` warnings and raw file bytes differed between Windows and Linux.
- **Root cause:** `Path.write_text` defaults to `os.linesep` (`\r\n` on Windows) when `newline` is omitted, and `csv.writer`/`DictWriter` defaults `lineterminator` to `"\r\n"`.
- **Fix:** Updated every file writer across `sim/runner.py`, `sim/chaos.py`, `runner.py`, and added `write_lf_text` in `output.py` using `newline="\n"` and `lineterminator="\n"` + `encoding="utf-8"`, regenerated `data/sample/`, and added `"crlf_files": []` to `data/sample/messy/manifest.json`.
- **Regression test added:** `tests/sim/test_simulator.py::test_generated_files_use_lf_newlines_only` (asserts zero `\r\n` bytes in simulated, chaos, runner output, and committed `data/sample/` text files)
- **Commit:** `56077ec` (LF-only writers commit)


---

## Entry 14 — Demand elasticity used index-count windows, global log-log tail distortion, and mismatched fallback TermSheet
- **Date/time:** 2026-12-04 22:10 IST
- **File / function:** `src/bondsmith/demand/elasticity.py` (`midpoint_arc_elasticity`, `point_elasticity`), `src/bondsmith/runner.py::run_folder`, `src/bondsmith/sim/runner.py`
- **What the AI generated:**
  1. `midpoint_arc_elasticity` chose its bracket as `nearest ± len(pts)//4` bid indices, making arc elasticity a function of bid count (`-204.1` on 80 bids) rather than price/yield width (`-62.6` on `±10 bp`).
  2. `point_elasticity` ran a global/kernel weighted log-log regression (`ln Q` vs `ln P`) across all points including the extreme tail (`Q -> min` at max price), blowing up the slope to `-415.8`.
  3. `data/sample/term_sheets/01_in_gsec_10y.yaml` used `bond_id="SAMPLE_IN_GSEC_10Y"` while `bidbook.csv` used `"GOI_2036_730"`, and `runner.py` silently fell back to the first `IN_GSEC` in `universe_1k.csv` (a ~2Y bond), producing `clearing_price=98.4476` instead of `~95.34`.
- **How it was caught:** Caught by manual Phase 5 quantitative review against independent calculation on `data/sample/bidbook.csv` (`±5bp=-53.7`, `±10bp=-62.6`, `±25bp=-52.3`, `clearing ~95.34`).
- **Root cause:** Index-based arc windowing, log-transform tail leverage in global OLS, and overly permissive preset-only TermSheet fallback without warning.
- **Fix:**
  1. Replaced index bracket with explicit yield/price window (`±10 bp` default around `clearing_yield` via `price_bond`, plus `±5/±10/±25 bp` table, `demand_per_bp`, and bid-yield SD/IQR dispersion on `DemandResult`).
  2. Replaced log-log OLS with Gaussian local-linear smoother + antitonic PAVA projection + Fritsch-Carlson monotone PCHIP spline evaluated as `(dQ/dP)*(P/Q)` at `clearing_price` (exact on linear demand `Q = a - bP`).
  3. Emitted `GOI_2036_730` (`2026-12-04 -> 2036-12-04`, `7.30%`, `IN_GSEC`) in `data/sample/term_sheets/01_in_gsec_10y.yaml`, removed silent cross-bond fallback in `runner.py`, and surfaced `DemandResult.warnings` into `pricing_warnings` and CLI output.
- **Regression test added:** `tests/demand/test_demand.py::test_linear_demand_exact_arc_and_point_elasticity`, `test_sample_bidbook_elasticity_benchmarks_and_dispersion`, `test_bid_splitting_invariance_and_fallback_warning`
- **Commit:** Fixed in Phase 5 review fix commit on `main` (`1eaf1d2`)


---

## Entry 15 — Decimal oracle `ACT/ACT_ICMA` lacked notional sub-period splitting on holiday-shifted payments
- **Date/time:** 2026-12-04 22:30 IST
- **File / function:** `src/bondsmith/pricing/decimal_oracle.py::_decimal_dcf`
- **What the AI generated:** For `ACT/ACT_ICMA`, `_decimal_dcf` divided `(end - start).days` linearly by `freq * (ref_end - ref_start).days` without splitting into `12/freq`-month notional sub-periods when `end > ref_end` (holiday-shifted payment dates under `Following`) or when `ref_end is None` (zero-coupon `ACT/ACT_ICMA`).
- **How it was caught:** Caught by `tests/metamorphic/test_pricing_metamorphic.py::test_float64_vs_decimal_oracle_500_random_bonds` on bond `DEC_005` (`ACT/ACT_ICMA` with `Following`), where `|float64 - Decimal| = 3.68e-6 > 1e-9`.
- **Root cause:** `_decimal_dcf` simplified multi-period / boundary-crossing `ACT/ACT_ICMA` intervals instead of mirroring `ActualActualICMA` notional-period splitting (`add_months(..., 12 // eff_freq)`).
- **Fix:** Updated `_decimal_dcf` for `ACT/ACT_ICMA` to split multi-period and holiday-extended intervals across `12/freq`-month notional periods matching `ActualActualICMA`.
- **Regression test added:** `tests/metamorphic/test_pricing_metamorphic.py::test_float64_vs_decimal_oracle_500_random_bonds` (500 random bonds across all 8 day counts within `< 1e-9`)
- **Commit:** `b03ab73` (Phase 6 commit)


---

## Entry 16 — Invalid fallback `instrument_type` values (`"fixed_bond"`, `"ust"`) in Web UI & `/api/v1/presets` samples
- **Date/time:** 2026-12-05 15:50 IST
- **File / function:** `src/bondsmith/web/app.js::loadSampleBond`, `src/bondsmith/api/app.py::_sample_pricer_bonds`
- **What the AI generated:** `loadSampleBond` defaulted missing `instrument_type` to `'fixed_bond'`, and `_sample_pricer_bonds()` used `"instrument_type": "ust"` for `US_TSY` and omitted `instrument_type` on `IN_GSEC`, even though `InstrumentType` defines `"fixed_rate"`, `"gsec"`, `"tbill"`, `"corp_bond"`, `"zero_coupon"`, `"step_up"`, `"amortising"`.
- **How it was caught:** Live uvicorn server logs while serving `http://127.0.0.1:8000` recorded `POST /api/v1/price` and `POST /api/v1/zspread` returning `422 Unprocessable Entity`.
- **Root cause:** UI client fallback and API sample helper used unvalidated string literals outside `InstrumentType` without a regression check posting every sample in `/api/v1/presets` to `/api/v1/price`.
- **Fix:** Changed `app.js` fallback to `'fixed_rate'`, added `"instrument_type": "gsec"` to the `IN_GSEC` sample and `"instrument_type": "fixed_rate"` to `US_TSY` in `_sample_pricer_bonds()`, and added `data:,` favicon in `index.html`.
- **Regression test added:** `tests/api/test_api_v1.py::test_system_presets_and_conventions_endpoints` (posts every sample returned by `/api/v1/presets` to `/api/v1/price`)
- **Commit:** `0453f4f` (Phase 8 commit)


---

## Entry 17 — Alpine reactive `Proxy` broke Chart.js canvas rendering & UI data-binding mismatches
- **Date/time:** 2026-12-05 15:58 IST
- **File / function:** `src/bondsmith/web/app.js::drawChart`, `src/bondsmith/web/index.html`, `src/bondsmith/web/styles.css`
- **What the AI generated:** Stored `Chart` instances in reactive `this.charts[canvasId]`, invoked `init()` twice (`Alpine.data` auto-init + `x-init="init()"`), bound `nss.rmse * 10000` instead of `nss.rmse_bps`, `c.from -> c.to` instead of `c.detail`, and `total_compared` / `max_clean_diff` instead of `parity_report.json` keys (`total_bonds`, `max_clean_abs_error`).
- **How it was caught:** Live Chrome DevTools inspection and screenshot review via the `browser` subagent caught `Uncaught TypeError: Cannot read properties of null (reading 'save')` across all 4 Chart.js canvases, blank parity diff cells (`NaN`), `undefined -> undefined` normalisation strings, and horizontal overflow on Pricer cash flows & `defaults_applied`.
- **Root cause:** Alpine 3 wraps `this.charts` in a `Proxy`, corrupting Chart.js internal canvas 2D state (`ctx.save()`); field names were inferred instead of checked directly against `NSSModel`, `IngestionReport`, and `parity_report.json`.
- **Fix:** Moved `_BONDSMITH_CHARTS` outside Alpine's reactive object with `requestAnimationFrame` resize handling on tab/theme switch, removed duplicate `x-init="init()"`, aligned every template binding to exact schema keys (`rmse_bps`, `detail`, `total_bonds`, `max_clean_abs_error`, `max_accrued_abs_error`, `max_ytm_abs_error`), and compacted table/badge layouts.
- **Regression verified:** Live Chrome DevTools re-verification & clean screenshots of all 6 dashboard pages with zero console or HTTP errors.
- **Commit:** `0453f4f` (Phase 8 commit)


---

## Entry 18 — `NaN`/`Infinity` API JSON payloads returned HTTP 500, Batch KPI label swapped, and quick parity overwrote full `parity_report.json`
- **Date/time:** 2026-12-05 16:30 IST
- **File / function:** `src/bondsmith/api/schemas.py`, `src/bondsmith/api/app.py`, `src/bondsmith/web/index.html`, `tests/parity/test_quantlib_parity.py`
- **What the AI generated:** API request schemas used bare `float` fields without `allow_inf_nan=False` (`POST /api/v1/price` with `"ytm": NaN` passed Python `json.loads` and crashed `JSONResponse` serialization with plain-text HTTP 500), lacked a global `Exception` `problem+json` handler, leaked temporary upload paths on malformed file errors, labeled Batch `rows_accepted / rows_read` as `Rows Read / Accepted`, and allowed `quick` pytest to overwrite `benchmarks/parity_report.json` (`200` bonds instead of `2,000`).
- **How it was caught:** Phase 8 manual review against a running server and the captured screenshots.
- **Root cause:** Python's standard `json.loads` accepts `NaN`/`Infinity` while Starlette's `JSONResponse` forbids them unless validated upfront by Pydantic (`allow_inf_nan=False` + `FiniteFloat`/`PositiveFloat`).
- **Fix:** Switched all API schema floats to `FiniteFloat`/`PositiveFloat` with `ConfigDict(extra="forbid", allow_inf_nan=False)`, added a `RequestValidationError` + global `Exception` (`500 application/problem+json` + `request_id`) handler and upload temp-path sanitization, fixed UI labels/bindings (Batch accepted/read & `>= 1,000` throughput gate, Demand window sync & `~1.5x` default bid-to-cover, Scenario parameter display, settled cashflow styling), injected `BONDSMITH_GIT_SHA` at build time, isolated quick parity output to `benchmarks/parity_report_quick.json`, and regenerated the full `2,000`-bond `benchmarks/parity_report.json`.
- **Regression test added:** `tests/api/test_api_v1.py::test_hypothesis_fuzz_post_endpoints_problem_json` & `test_phase8_review_contracts_and_ui_bindings`
- **Commit:** `d2dc1bd` (Phase 8 review fixes commit)


---

## Entry 19 — Term-sheet-only input folders priced `0` bonds without explicit quotes or `config.yaml`
- **Date/time:** 2026-12-05 17:50 IST
- **File / function:** `src/bondsmith/runner.py::run_folder`, `src/bondsmith/domain/settlement.py::resolve_settlement_date`
- **What the AI generated:** `run_folder` raised `ValuationDateError("Unable to resolve settlement date...")` for every unquoted bond whenever `input_dir` lacked `quotes.csv`, `config.yaml`, or `--valuation-date` (ignoring curve files in `input_dir` as well as bundled fallback defaults), and failed to route unquoted bonds through an input folder's curve (`price_off_curve`) or `spread_bps` quotes, pricing `0` bonds on unseen term-sheet-only directories.
- **How it was caught:** Caught by manual review testing a bare folder with `ISIN,Cpn,Maturity,Issue,Freq,Basis` and two rows (`Bonds Priced 0`).
- **Root cause:** Settlement resolution inside `run_folder` stopped at `input config.yaml` without cascading through `input curve as_of_date -> bundled default data/sample/config.yaml`, and pricing resolution lacked the `curve file -> --default-yield / input config -> bundled default yield` chain.
- **Fix:** Added `resolve_settlement_date_with_source`, `_load_bundled_default_config`, `BONDSMITH_DEFAULT_YIELD` / `Makefile` `VALUATION_DATE` / `DEFAULT_YIELD`, curve-file pricing (`price_off_curve`, `quote_source="curve"`), `spread_bps` pricing, and bundled fallbacks flagged with `quote_source="default_yield"` + loud warnings in `pricing_warnings` and CLI output.
- **Regression test added:** `tests/generalization/test_holdout_generalization.py::test_term_sheet_only_folder_fallback_determinism_and_warnings`, `test_folder_with_own_curve_prices_off_curve`, and `test_env_override_valuation_date_and_default_yield`
- **Commit:** Final review fixes commit on `main`
