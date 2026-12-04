---
name: input-ingestion
description: Builds the Bondsmith schema-tolerant ingestion layer — reads CSV, TSV, JSON, JSON Lines, YAML and XLSX term sheets, quotes, curves and bid books; maps unknown or aliased column names to the canonical schema; normalises units, dates, frequencies and convention names; drops unsupported fields; fills defaults from presets; quarantines bad rows; and emits an ingestion report. Use for anything in src/bondsmith/ingest or for any input-format question.
---

# Schema-Tolerant Ingestion

## Goal
Yubi will feed unseen files with unknown column names and extra fields. The engine must accept them, keep every field useful for pricing, ignore the rest transparently, and never crash.

## Pipeline (each step a separate, tested function)
1. **Detect** format by extension + content sniffing: `.csv/.tsv` (sniff delimiter `, ; | \t`, handle UTF-8 BOM, quoted fields), `.json` (single object, array, or `{"bonds": [...]}` envelope), `.jsonl`, `.yaml/.yml`, `.xlsx` (first sheet or named sheet, via openpyxl). Reject others with a typed error.
2. **Detect record kind** from columns: `term_sheet`, `quote`, `curve_point`, `bid`, or combined `term_sheet+quote` (one row has both bond terms and a price/yield).
3. **Header normalisation**: lowercase, trim, strip units/brackets (`"Coupon (%)"` → `coupon`), convert spaces/dashes/camelCase to snake_case.
4. **Alias mapping** to canonical fields through a versioned alias table in `src/bondsmith/ingest/aliases.yaml` (e.g. `cpn, coupon, coupon_pct, interest_rate, rate` → `coupon_rate`; `mat, maturity, redemption_date` → `maturity_date`; `isin, security_id, sec_id` → `bond_id`; `basis, daycount, dcc, accrual_basis` → `day_count`). Exact match after normalisation only. Fuzzy matching (rapidfuzz, deterministic) may only **suggest** mappings in the report, never auto-apply.
5. **Unknown fields**: drop them from the canonical model but keep them in the report (`ignored_fields`) and optionally pass them through untouched in the output (`passthrough` column) so nothing is lost.
6. **Value normalisation**:
   - Rates: `"8.25%"` → 0.0825; `"825bp"` → 0.0825; numeric > 1 → percent; ≤ 1 → decimal; override with `--rate-unit`. Log every conversion.
   - Dates: ISO, `DD-MM-YYYY`, `DD/MM/YYYY`, `DD-Mon-YYYY`, `YYYYMMDD`, Excel serial numbers. Default `dayfirst=True` (Indian market), configurable; flag genuinely ambiguous rows.
   - Frequency: `annual/A/1`, `semi-annual/semiannual/S/2`, `quarterly/Q/4`, `monthly/M/12`, `zero/0`.
   - Day count: map all common spellings (`Actual/Actual (ICMA)`, `ACT/ACT ISMA`, `A/A`, `30/360`, `30E/360`, `ACT/365 Fixed`, `A/365F`, `ACT/360`) to registry keys.
   - Business day: `Following/F`, `Modified Following/MF`, `Preceding/P`, `Unadjusted/None`.
   - Numbers: strip thousands separators, Indian lakh/crore formats (`1,00,000`), currency symbols.
7. **Defaults & presets**: missing fields filled from a preset (explicit `preset` column, or inferred from `market/country/instrument_type`), else from documented global defaults. Every default applied is listed in the report per row.
8. **Validation** (pydantic v2 + cross-field rules): maturity > issue; coupon ≥ 0; frequency in allowed set; settlement within [issue, maturity]; first/penultimate coupon dates consistent; price > 0. Invalid rows → `quarantine` with the exact reason; valid rows continue.
9. **Ingestion report** (JSON + shown in UI): rows read / accepted / quarantined, column mapping table, ignored fields, conversions, defaults, warnings, suggested mappings, input file SHA-256.

## Canonical term-sheet fields (support as many as possible)
Identity: `bond_id`, `isin`, `name`, `issuer`, `sector`, `rating`, `currency`, `market`, `instrument_type`.
Terms: `face_value`, `issue_price`, `issue_date`, `dated_date` (interest accrual start), `first_coupon_date`, `penultimate_coupon_date`, `maturity_date`, `coupon_type` (fixed | zero | step_up | amortising | tbill_discount), `coupon_rate`, `coupon_steps` (date→rate list), `frequency`, `day_count`, `business_day_convention`, `calendar`, `end_of_month`, `settlement_days` (T+1 India default), `ex_coupon_days` / `record_date_days`, `redemption_value` (premium redemption), `amortisation_schedule` (date→principal %), `call_schedule` / `put_schedule` (date→price, for yield-to-worst; stretch goal).
Quote: `settlement_date`/`trade_date`, `clean_price` | `dirty_price` | `yield` | `spread_bps`, `quote_type`, `bid`, `ask`.
Curve point: `curve_id`, `tenor` (years or `3M/6M/1Y/10Y`), `par_yield` | `zero_rate` | `discount_factor`, `as_of_date`.
Bid: `investor_id`, `bid_price` | `bid_yield`, `quantity`, `issue_id`.

## Constraints
- Ingestion is pure and deterministic; no network.
- Never guess silently. Every transformation is visible in the report.
- Streaming/chunked reading for big CSVs (≥ 1M rows) — do not load everything into Python objects if a columnar path exists.
