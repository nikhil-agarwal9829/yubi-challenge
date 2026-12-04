---
name: ui-design
description: Builds the Bondsmith professional web interface — a no-build static single-page app (HTML + Alpine.js + Chart.js, all vendored locally) served by FastAPI, with Pricer, Batch Upload, Market/Curves, Scenarios, Demand and System pages. Use when creating or styling anything in src/bondsmith/web or the API endpoints it calls.
---

# Professional UI

## Goal
A clean, fintech-grade dashboard reviewers can open at http://localhost:8000 after `make serve`. It covers the "User Interface Design" section of SUBMISSION.md and makes the live demo smooth.

## Tech (no build step — keeps Docker under 3 min and fully offline)
- Plain HTML + CSS (custom design tokens, CSS variables) + Alpine.js for state + Chart.js for charts.
- Vendor alpine.min.js, chart.umd.min.js and one font (Inter or IBM Plex) into `src/bondsmith/web/vendor/` with pinned versions noted in `web/vendor/VERSIONS.md`. No CDNs.
- Dark and light theme toggle; fully responsive; keyboard accessible; numbers right-aligned in tabular-nums font; prices to 6 dp, yields in % to 4 dp, bp for spreads.

## Pages (left sidebar navigation)
1. **Pricer**: form (or paste YAML/JSON term sheet, or pick a preset), choose input = yield | clean price | dirty price | curve; outputs as KPI cards (clean, dirty, accrued, YTM, mod. duration, convexity, DV01), cash-flow table (date, coupon, principal, DCF, discount factor, PV), price–yield curve chart with the current point marked.
2. **Batch Upload**: drag-and-drop CSV/JSON/JSONL/YAML/XLSX → **Ingestion Report** panel (column mapping table, ignored fields, conversions, defaults, quarantined rows with reasons) → results table with search/sort/pagination → download results CSV/JSON + output hash + throughput (bonds/sec).
3. **Market & Curves**: par vs zero curve chart, curve table, upload or simulate a curve, Z-spread for a selected bond.
4. **Scenarios**: shock slider (−300 to +300 bp) and preset scenarios (steepener, flattener…); portfolio P&L and per-bond price change; analytic (duration+convexity) vs full-revaluation comparison.
5. **Demand**: bid book upload or simulate → demand curve chart, clearing price/yield for chosen issue size, price elasticity of demand, bid-to-cover ratio.
6. **System**: version, git commit SHA, parity report summary (max error vs QuantLib), benchmark summary, link to `/docs` (OpenAPI).

## API (FastAPI, all JSON, OpenAPI documented)
`POST /api/v1/price`, `/yield`, `/risk`, `/cashflows`, `/batch` (multipart file), `/ingest/preview`, `/curve/bootstrap`, `/zspread`, `/scenario`, `/demand`; `GET /api/v1/presets`, `/conventions`, `/health`, `/version`.
Errors return RFC 7807 problem+json with field-level messages. Request size limits and row limits are configurable.

## Constraints
- Keep JS small and readable (one `app.js` per page or one Alpine component file).
- UI never computes finance itself; it only calls the API.
- Test: API tests with TestClient for every endpoint; a smoke test that `/` and every static asset return 200.
