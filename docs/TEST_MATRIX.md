# Bondsmith Verification & Test Matrix

Complete mapping from financial invariants, mathematical properties, differential parity contracts, and systems guards to executable test evidence in `tests/`.

**Latest Verified Baseline:** `268 passed, 0 failed` in quick profile locally (`267 passed, 1 skipped` inside Docker `bondsmith:test` where `test_repo_pins_valid` skips cleanly; `88%` line coverage across `6,480` statements in `src/bondsmith/`, deterministic Hypothesis profiles `derandomize=True`). In CI `full-proof` (`BONDSMITH_TEST_PROFILE=full`), the 2,000-bond QuantLib parity suite writes [`benchmarks/parity_report.json`](../benchmarks/parity_report.json) (`max_clean_abs_error = 2.501e-12`, `max_accrued_abs_error = 1.243e-14`, `max_ytm_abs_error = 9.767e-14`), alongside 500-bond Decimal oracle and 2,000-bond backend parity checks. Full multi-repeat benchmark suite (`src/bondsmith/benchmark.py`) runs under `make bench`.

---

## 1. Pricing & Fixed-Income Invariants (`tests/invariants/`, `tests/unit/`, `tests/edge/`)

| Property / Invariant | Proof Method | Test File | Test Function(s) |
|---|---|---|---|
| Price strictly decreasing & convex in yield | Hypothesis (`quick`=25, `full`=200) | `tests/invariants/test_pricing_invariants.py` | `test_price_monotonic_convex_and_decimal_oracle` |
| Par bond on coupon date (`coupon == yield` ⇒ `clean == 100`, `accrued == 0`) | Exact closed-form assertion | `tests/invariants/test_pricing_invariants.py` | `test_par_bond_on_coupon_date_and_zero_coupon_duration` |
| Zero-coupon Macaulay duration equals time to maturity | Exact analytical invariant | `tests/invariants/test_pricing_invariants.py` | `test_par_bond_on_coupon_date_and_zero_coupon_duration` |
| Pull-to-par convergence as settlement approaches maturity | Coupon-date step monotonicity | `tests/invariants/test_pricing_invariants.py` | `test_pull_to_par_monotonic_convergence` |
| Accrued bounds (`0 <= accrued <= coupon` or `<= 0` ex-div) & undiscounted CF sum | Hypothesis across frequencies & day counts | `tests/invariants/test_pricing_invariants.py` | `test_accrued_bounds_and_cashflow_sum` |
| YTM round-trip (`Price(YTM(P)) == P` within `1e-10`) & face-value linearity | Hypothesis across `[100, 1000]` + `3.5x` scaling | `tests/invariants/test_pricing_invariants.py` | `test_ytm_roundtrip_and_linearity` |
| Analytic DV01 / Modified Duration / Convexity match 1bp central finite differences | Hypothesis central-difference check | `tests/invariants/test_pricing_invariants.py` | `test_analytic_risk_matches_finite_differences` |
| Yield-price elasticity identity (`E_y == -ModDur * y`) | Exact identity verification | `tests/invariants/test_pricing_invariants.py` | `test_analytic_risk_matches_finite_differences` |
| Worked ISDA / ICMA / SEBI / RBI / T-Bill / Step-up / Amortising / Ex-coupon examples | Independent hand-checked references | `tests/unit/test_conventions_and_pricing.py` | `test_day_count_worked_examples`, `test_calendars_bdc_and_indian_presets`, `test_tbill_stepup_amortising_premium_and_exdiv` |
| Leap years (Feb 29), EOM rules, `30/360` day-31 rules, short/long stubs, holiday-rolled maturity/coupons, extreme yields | Deterministic boundary & edge suite | `tests/edge/test_bond_edge_cases.py` | `test_leap_year_and_eom_schedule`, `test_short_and_long_stubs_and_forward_generation`, `test_thirty_360_day31_rules`, `test_settlement_boundaries_and_extreme_yields`, `test_holiday_rolled_coupon_settlement_accrued`, `test_thirty_360_day31_settlement_period_additivity`, `test_holiday_shifted_discounting_and_decimal_parity`, `test_maturity_on_holiday_settlement_and_feb28_clamped_icma` |
| Brent YTM safeguard/fallback, Z-spread errors, amortising ex-coupon Decimal checks | Branch & error-path unit checks | `tests/unit/test_phase6_edge_coverage.py` | `test_ytm_brent_solver_and_decimal_amortising_exdiv` |

---

## 2. Differential Parity vs External & High-Precision Oracles (`tests/parity/`, `tests/metamorphic/`)

| Oracle / Target | Tolerance & Scope | Test File | Test Function(s) |
|---|---|---|---|
| **QuantLib 1.44 Bond Parity** (clean, accrued, YTM; `ACT/365F`, `ACT/360`, `30/360_US`, `30/360_US_SIA`, `30E/360`, `ACT/ACT_ICMA`, `ACT/ACT_ISDA`; `WeekendsOnly`, `IN_NSE`, `US_SIFMA`; EOM, day 29/30/31, stubs, zero-coupon) | `clean < 1e-8`, `accrued < 1e-8`, `ytm < 1e-10`; writes `benchmarks/parity_report.json` | `tests/parity/test_quantlib_parity.py` | `test_quantlib_parity_seeded_universe` |
| **QuantLib Curve Parity** (bootstrapped discount factors across interpolators + curve PV pricing) | `DF` and bond PV match `ql.Piecewise*` within tight tolerance | `tests/parity/test_curve_parity.py` | `test_bootstrapped_discount_factors_and_curve_pricing_vs_quantlib` |
| **Multi-Backend Parity (`scalar` / `numpy` / `numba`) & Fast Schedule Path** (2,000-bond universe, 1,000-bond `_try_fast_regular_schedule` parity, sample portfolio + Hypothesis property check + cache/env selection) | `clean`, `dirty`, `accrued`, `ytm`, duration, convexity within `< 1e-12`; fast-path schedule times/amounts match `generate_schedule` `< 1e-13`; identical `output_sha256` across backends | `tests/parity/test_backend_parity.py` | `test_2000_bond_backend_parity_price_accrued_ytm_and_risk`, `test_fast_regular_schedule_matches_full_generate_schedule`, `test_sample_universe_output_hash_invariant_across_backends`, `test_property_single_bond_and_hash_invariance_across_backends`, `test_schedule_cache_backend_selection_and_extreme_ytm_batches`, `test_cli_backend_and_quick_bench_smoke`, `test_numba_python_fallback_and_backend_error_guards` |
| **50-Digit Decimal Oracle** (`500` seeded random bonds across all 8 day counts including `ACT/365L`, ZCBs, ex-coupon, EOM, all BDCs & calendars) | `clean`, `dirty`, `accrued` within `1e-9` per 100 | `tests/metamorphic/test_pricing_metamorphic.py` | `test_float64_vs_decimal_oracle_500_random_bonds` |

---

## 3. Metamorphic Relations (`tests/metamorphic/`)

| Relation | Property Proved | Test File | Test Function(s) |
|---|---|---|---|
| Whole-coupon-period shift invariance (`30/360_US`, `30/360_US_SIA`, `30E/360`; `freq` ∈ `{1,2,4,12}`) | Shifting issue, maturity, & settlement by `+1` period leaves price, accrued, duration, convexity, & DV01 invariant (`1e-11`) | `tests/metamorphic/test_pricing_metamorphic.py` | `test_whole_coupon_period_shift_invariance` |
| 4-year Gregorian leap-cycle shift invariance (`ACT/365F`, `ACT/360`, `ACT/ACT_ISDA`, `ACT/ACT_ICMA`) | Shifting all schedule & settlement dates by `+48` months leaves price & accrued invariant (`1e-11`) | `tests/metamorphic/test_pricing_metamorphic.py` | `test_four_year_leap_cycle_shift_invariance` |
| Batch permutation invariance | Shuffling `TermSheet`, `CurvePoint`, and `Bid` order leaves every per-bond price, curve zero/DF, and `DemandResult` unchanged | `tests/metamorphic/test_pricing_metamorphic.py` | `test_batch_permutation_invariance` |

---

## 4. Yield Curves, Scenarios & Primary Demand (`tests/invariants/`, `tests/unit/`, `tests/scenario/`, `tests/demand/`)

| Domain / Property | Proof Method | Test File | Test Function(s) |
|---|---|---|---|
| Par bond reprices strictly to `100.00` off bootstrapped curve across all 9 tenors × 4 interpolators × 3 day counts (`< 1e-8`) | Real dated schedule bootstrap check on `data/sample/curve_par.csv` | `tests/invariants/test_curve_invariants.py` | `test_par_bond_reprices_to_par_across_interpolators_and_tenors` |
| Bootstrapping, NSS fit recovery, `bootstrap_from_bonds`, & Z-spread round-trip | Unit & boundary verification across all 4 interpolators | `tests/unit/test_curves.py`, `tests/unit/test_phase6_edge_coverage.py` | `test_bootstrap_reprices_every_par_instrument`, `test_bootstrap_from_bonds_tbill_and_gsec`, `test_nss_fit_recovery_and_determinism`, `test_zspread_round_trip_and_price_bond_curve_integration`, `test_curve_interpolation_bootstrap_and_zspread_edge_cases` |
| Parallel, steepener, flattener, & spread shocks (`0 bp` ⇒ `0` P&L; Taylor approximation error decays cubically $\mathcal{O}(\Delta y^3)$) | Quantitative finite-order scaling test + holdout seed | `tests/scenario/test_scenarios.py` | `test_zero_bp_shock_produces_zero_pnl`, `test_duration_convexity_error_decays_cubic_in_shock_size`, `test_non_parallel_shocks_and_spread_widening`, `test_scenario_cli_and_run_outputs`, `test_scenario_holdout_seed` |
| Downward-sloping demand schedule, clearing iff total bid >= issue size, pro-rata tie allocation, discriminatory >= uniform revenue | Hypothesis over random bid books + exact auction check | `tests/demand/test_demand.py` | `test_demand_clearing_pro_rata_elasticity_and_revenue_ordering`, `test_undersubscribed_auction_does_not_clear`, `test_random_bidbook_clearing_and_elasticity_invariants` |
| Economic window arc elasticity (`±5/±10/±25 bp`), PAVA+PCHIP point elasticity (exact on `Q = a - bP`), bid-splitting invariance, & fallback warnings | Analytic linear demand (`< 1e-6`), `GOI_2036_730` sample benchmark, & lot-splitting invariance | `tests/demand/test_demand.py` | `test_demand_cli_and_holdout_seed`, `test_linear_demand_exact_arc_and_point_elasticity`, `test_sample_bidbook_elasticity_benchmarks_and_dispersion`, `test_bid_splitting_invariance_and_fallback_warning` |

---

## 5. Schema-Tolerant Ingestion, Simulator & Adversarial Fuzzing (`tests/ingest/`, `tests/sim/`, `tests/adversarial/`, `tests/generalization/`)

| Capability / Safety Bound | Proof Method | Test File | Test Function(s) |
|---|---|---|---|
| All 6 formats (`CSV`, `TSV`, `JSON`, `JSONL`, `YAML`, `XLSX`), chaos round-trip invariance, chunked CSV streaming, quarantine reasons, & fuzzy header suggestions (`>= 75`) | Format round-trip, streaming memory check, & quarantine report audit | `tests/ingest/test_ingestion_pipeline.py`, `tests/sim/test_simulator.py` | `test_ingest_all_supported_formats`, `test_quarantine_missing_required_and_duplicates`, `test_record_kind_detection_variants`, `test_empty_header_only_and_unsupported_files`, `test_chunked_streaming_csv`, `test_cli_ingest_command`, `test_every_ignored_column_gets_suggestion`, `test_chaos_roundtrip_recovers_exact_clean_universe` |
| Decimal-exact unit normalisation (`8.25%`, `8.25`, `0.0825`, `825bp`), column-level unit inference, decimal comma bounds, & Indian lakh/crore numbers | Hypothesis representation invariance + unit regression tests | `tests/ingest/test_ingestion_pipeline.py`, `tests/unit/test_normalisers.py`, `tests/unit/test_phase6_edge_coverage.py` | `test_decimal_comma_and_out_of_bounds_coupon`, `test_column_level_rate_unit_inference_coupons_yields_spreads`, `test_decimal_exactness_no_float_scaling_artifacts`, `test_coupon_representation_invariance_across_units`, `test_normalise_*`, `test_sniffer_formats_delimiters_and_errors`, `test_normalise_edge_formats_and_errors` |
| Hypothesis fuzzing of malformed pydantic models, arbitrary cell values, and corrupt binary input files (only typed errors; never NaN or unhandled crash) | Hypothesis fuzzers & adversarial YTM inputs | `tests/adversarial/test_fuzz_models.py`, `tests/ingest/test_ingestion_pipeline.py` | `test_malformed_termsheet_raises_typed_validation_error`, `test_unknown_conventions_raise_typed_error_on_pricing`, `test_hypothesis_fuzz_bid_and_quote_rejection`, `test_curvepoint_and_bid_edge_validators`, `test_hypothesis_fuzz_raw_corrupt_files_never_crash_untyped`, `test_solve_ytm_adversarial_inputs_raise_typed_errors`, `test_fuzz_arbitrary_headers_and_cells_never_crash` |
| Seeded simulator determinism, chaos parity, holdout generalization on unseen schemas/seeds | Seeded SHA-256 verification + fresh holdout run | `tests/sim/test_simulator.py`, `tests/generalization/test_holdout_generalization.py` | `test_simulator_determinism_by_file_hash`, `test_universe_diversity_quotes_and_bidbook`, `test_stress_scenarios_and_holdout_seed`, `test_fresh_holdout_seed_determinism_and_invariants`, `test_unseen_holdout_schema_folder_run` |

---

## 6. Determinism, Packaging, API & Supply-Chain Integrity (`tests/determinism/`, `tests/unit/`, `tests/api/`)

| Guard / Verification | What It Proves | Test File | Test Function(s) |
|---|---|---|---|
| Two-process `PYTHONHASHSEED` determinism | Separate subprocess runs on `data/sample` produce bit-identical `results.json`, `results.csv`, `demand.json`, `scenario.json`, & `output_hash.txt` | `tests/determinism/test_subprocess_determinism.py` | `test_two_separate_processes_produce_bit_identical_outputs` |
| LF-only writer invariant | Generated sample, chaos, and output files contain zero `\r\n` bytes across Windows & Linux | `tests/sim/test_simulator.py`, `tests/unit/test_phase6_edge_coverage.py` | `test_generated_files_use_lf_newlines_only`, `test_curve_interpolation_bootstrap_and_zspread_edge_cases` |
| No wall-clock API calls in `src/` | Static scan banning `date.today()` / `datetime.now()` inside `src/` | `tests/determinism/test_no_wallclock.py` | `test_no_wallclock_calls_in_src` |
| Strict Dockerfile 64-hex digest & workflow 40-hex SHA pin check | Fails if any base image digest or GitHub Action SHA is missing/malformed | `tests/unit/test_check_pins.py` | `test_repo_pins_valid`, `test_check_pins_rejects_bad_digest_length` |
| CLI & FastAPI v1 API / Web UI Smoke & Offline Guards | All 14 `/api/v1/*` endpoints, RFC 7807 `problem+json` validation (`NaN`/`Infinity` rejection + global `500` path-scrubbing handler + Hypothesis POST fuzzing), upload/row limits (`413`/`422`), UI bindings, static asset `200`s, vendor SHA-256 checksums, zero external URLs in `web/` | `tests/unit/test_phase1_smoke.py`, `tests/unit/test_phase6_edge_coverage.py`, `tests/api/test_health.py`, `tests/api/test_api_v1.py`, `tests/api/test_ui_assets.py` | `test_cli_version_flag`, `test_cli_subcommands_smoke`, `test_cli_error_exits_and_simulate_no_chaos`, `test_health_and_version_endpoints`, `test_system_presets_and_conventions_endpoints`, `test_price_yield_risk_and_cashflows_endpoints`, `test_curve_zspread_scenario_and_demand_endpoints`, `test_batch_preview_and_rfc7807_error_limits`, `test_phase8_review_contracts_and_ui_bindings`, `test_hypothesis_fuzz_post_endpoints_problem_json`, `test_ui_index_and_vendored_assets_return_200`, `test_web_assets_contain_zero_external_urls`, `test_vendored_asset_sha256_checksums_match_versions_md` |
