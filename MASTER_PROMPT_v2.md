# Bondsmith — Master Prompt v2 (phased)

**Setup (do once):**
1. Make sure `AGENTS.md`, `.agents/`, `docs/` and this file are in the **root** of the repo folder (not inside a subfolder).
2. Open that root folder in Antigravity → Agent panel → **Planning** mode.
3. Paste one phase at a time. For each one: read the plan → approve → let it code → check that `make test` passes → `git commit` → next phase.

Skills in `.agents/skills/`: bond-math-conventions · input-ingestion · market-simulation · invariant-testing · perf-benchmarking · ui-design · submission-writer · defense-prep. Type `/<skill-name>` to force one.

| Phase | What | Marks it targets | Time box |
|---|---|---|---|
| 0 | Plan | all | 20 min |
| 1 | Skeleton, Docker, CI | Rigor 25% | 1.5 h |
| 2 | Canonical schema + ingestion | Correctness 35% (unseen inputs) | 3 h |
| 3 | Conventions + core pricing math | Correctness 35% | 4 h |
| 4 | Curves + market-data simulator | Quant depth 20% | 3 h |
| 5 | Demand elasticity + scenarios | Quant depth 20% | 2 h |
| 6 | Full test suite + QuantLib parity | Correctness 35% | 4 h |
| 7 | Performance backends + benchmarks | Performance 20% | 3 h |
| 8 | API + professional UI | Rigor + Section 3 | 4 h |
| 9 | Docs, audit, defense prep | Defense 20% | 3 h |

---

## PHASE 0 — Plan (no code)

```
Read AGENTS.md and every SKILL.md in .agents/skills before doing anything.

Project: Yubi Engineering Campus Challenge, Problem 1 — "Construct a deterministic, high-throughput bond pricing engine that handles market data, complex term-sheet conventions, day-count fractions, cash-flow schedules, price elasticity of demand." Engine name: Bondsmith.
Marks: Correctness & invariants 35%, engineering rigor 25%, performance & quantitative depth 20%, live defense 20%. Evaluators will run it on UNSEEN data with unknown schemas, stress workloads and edge cases; hardcoding is disqualified. Deadline Sunday 5 PM IST, code freeze Sunday 3 PM.

Architecture is fixed: raw file (CSV/TSV/JSON/JSONL/YAML/XLSX) → ingest (format detection, header normalisation, alias mapping to a canonical schema, unit/date/convention normalisation, drop unsupported fields but report them, fill defaults from presets, quarantine invalid rows, ingestion report) → canonical pydantic models → conventions registry (day count, business day, calendars, Indian presets) → schedule → pricing (price, accrued, YTM, risk; scalar/numpy/numba backends; Decimal oracle) → curves (bootstrap, Z-spread, NSS) → demand (price elasticity of demand, clearing yield) → scenarios → outputs (CSV/JSON + output hash) exposed via CLI, FastAPI and a no-build professional web UI. Seeded market-data simulator generates all sample and stress data.

Produce an implementation plan artifact with: final folder/module map, canonical schema (every field, type, required/optional, default, validation rule), public Python API, CLI commands, REST endpoints, UI pages, test plan per layer, Docker/Makefile targets, risks to the 3-minute `make run` limit, and how phases 1–9 map to the marks. Do not write code until I approve.
```

## PHASE 1 — Reproducible skeleton, Docker, CI

```
Implement Phase 1 only.
- Folder structure exactly as in AGENTS.md, with empty-but-importable modules and a version module.
- pyproject.toml managed by uv, Python 3.11, every dependency pinned with ==. Runtime: numpy, numba, pydantic, pyyaml, openpyxl, fastapi, uvicorn, python-multipart, typer, rich, orjson. Dev: pytest, pytest-cov, hypothesis, QuantLib, mypy, ruff, httpx. Generate and commit uv.lock.
- Dockerfile: multi-stage; base image pinned by tag AND sha256 digest; `uv sync --frozen --no-dev` in the runtime stage (a separate test stage installs dev deps); non-root user; HEALTHCHECK on /api/v1/health; EXPOSE 8000; .dockerignore.
- Makefile targets: run, serve, test, test-full, bench, data, lint, typecheck, docker-build, clean. `make run` = docker build + run container that: generates sample data (seeded), runs the batch demo on data/sample, runs the quick test suite, runs the quick benchmark, prints a summary table and the output hash. `make serve` = UI + API at http://localhost:8000.
- GitHub Actions CI: lint, typecheck, tests, docker build.
- Placeholder CLI `bondsmith --version`.
Run `make run`, show me the wall-clock time and output.
```

## PHASE 2 — Canonical schema + schema-tolerant ingestion (skill: input-ingestion)

```
Implement Phase 2 following the input-ingestion skill exactly.
- domain/: pydantic v2 canonical models: TermSheet (all fields in the skill, including dated_date, first/penultimate coupon dates, coupon_type, coupon_steps, amortisation_schedule, redemption_value, ex_coupon_days, settlement_days, calendar, end_of_month, call/put schedules stored even if YTW is a stretch goal), Quote, CurvePoint, Bid, IngestionReport, PricingResult. Cross-field validators.
- ingest/: format sniffing for csv/tsv/;-csv/json/json-envelope/jsonl/yaml/xlsx; record-kind detection; header normalisation; aliases.yaml (large, covering common Bloomberg/Refinitiv/NSE/CCIL-style column names); value normalisers (rates, bp, %, dates incl. Excel serials and dayfirst, frequencies, day-count and BDC spellings, Indian number formats); preset inference and defaults; quarantine with reasons; passthrough of unknown fields; IngestionReport with file SHA-256; chunked reading for large CSVs.
- CLI: `bondsmith ingest <file> --report report.json`.
- Unit tests for every normaliser and the alias table. Run make test.
```

## PHASE 3 — Conventions + core pricing math (skill: bond-math-conventions)

```
Implement Phase 3 following bond-math-conventions.
- conventions/: registry; day counts ACT/365F, ACT/360, 30/360 US, 30/360 US SIA, 30E/360, ACT/ACT ICMA, ACT/ACT ISDA, ACT/365L; business-day rules; calendars WeekendsOnly + IN_NSE + US_SIFMA from pinned CSVs in data/reference; presets IN_GSEC, IN_TBILL, IN_CORP_SEBI, US_TSY, EUROBOND — verify Indian conventions on official RBI/SEBI/FIMMDA/NSE sources and cite them in docstrings and data/reference/SOURCES.md.
- schedule/: backward/forward generation, EOM rule, first/penultimate coupon dates, short/long stubs, step-up coupons, amortisation, premium redemption, ex-coupon.
- pricing/ (scalar backend first): accrued interest, dirty/clean price, YTM (Newton + Brent fallback, typed ConvergenceError), T-bill discount yield, Macaulay/modified duration, convexity, DV01, yield elasticity; Decimal reference implementation of price/accrued.
- CLI: `bondsmith price <file> --yield 7.4 --settle 2026-12-07`, `bondsmith yield <file> --clean-price 101.25`, `bondsmith cashflows <file>`.
- Unit tests with source-cited hand examples. Run make test.
```

## PHASE 4 — Curves + market-data simulator (skill: market-simulation)

```
Implement Phase 4.
- curves/: bootstrap zero curve from par yields (and from T-bill/G-Sec prices), interpolation strategies (linear on zero rates, log-linear on discount factors, monotone-convex or cubic — pick and justify), Nelson-Siegel-Svensson fit, price-off-curve, Z-spread solver.
- sim/: everything in the market-simulation skill: NSS base curve (cite sources for realistic ranges), curve dynamics (Vasicek/Hull-White or PCA shocks), rating spreads, universe generator across all presets and coupon types, quotes (noise, stale, yield-quoted), bid books, chaos/messy-file generator in all formats with a manifest of intentional errors, stress scenario definitions.
- `make data` writes data/sample (small, committed) deterministically. CLI: `bondsmith simulate --n 10000 --seed 42 --out data/gen/`.
- Tests: simulator determinism (file hashes), all generated bonds validate, chaos files round-trip through ingestion to the clean universe. Run make test.
```

## PHASE 5 — Price elasticity of demand + scenarios

```
Implement Phase 5.
- demand/: build the aggregate demand curve from a bid book (price or yield bids), price elasticity of demand (midpoint arc elasticity and point elasticity on a fitted curve), clearing price/yield for a given issue size (uniform-price and discriminatory-price auction modes), bid-to-cover ratio, allocation per investor. Document clearly in code that "price elasticity" is covered in two senses: price sensitivity to yield (duration/convexity/DV01/yield elasticity, Phase 3) and price elasticity of demand (this module).
- scenarios/: apply curve shocks (parallel, steepener, flattener, butterfly, spread widening) to a portfolio; full revaluation vs duration+convexity approximation; portfolio P&L.
- CLI: `bondsmith demand <bidbook> --issue-size 500`, `bondsmith scenario <portfolio> --shock +200bp`.
- Tests per invariant-testing items 11–12. Run make test.
```

## PHASE 6 — Full proof suite (skill: invariant-testing)

```
Implement Phase 6: complete every layer in the invariant-testing skill (unit, parity vs QuantLib on ≥2,000 seeded random bonds across all conventions, invariants, metamorphic, Decimal oracle, edge, adversarial, determinism, ingest, api placeholders, sim, scenario, demand). Write benchmarks/parity_report.json (max/mean abs error per output and per convention). Hypothesis profiles: `quick` for make run, `full` for make test-full. Target ≥90% coverage. Every bug found in earlier AI-generated code → docs/AI_AUDIT_LOG.md entry + regression @example. Show me the parity report, coverage and the audit log.
```

## PHASE 7 — Performance (skill: perf-benchmarking)

```
Implement Phase 7: numpy vectorised and numba backends behind PricingBackend; columnar batch path (struct-of-arrays) from ingestion straight into the kernel; schedule cache keyed by term-sheet hash; optional process-pool sharding for batches; tests that all backends agree to 1e-12. benchmarks/run_benchmarks.py → results.json + RESULTS.md: throughput (1k/10k/100k/1M), latency p50/p95/p99 with warm-up, YTM iterations and fallback rate, peak memory, ingestion throughput (rows/s for CSV vs XLSX), API latency under concurrent load (simple async load script), environment details. 10x bottleneck analysis written up. Confirm `make run` < 3 min in Docker.
```

## PHASE 8 — API + professional UI (skill: ui-design)

```
Implement Phase 8 following the ui-design skill: FastAPI endpoints (all listed in the skill, versioned /api/v1, OpenAPI docs, problem+json errors, upload size/row limits), and the no-build web UI with Pricer, Batch Upload (with ingestion report panel), Market & Curves, Scenarios, Demand, System pages; dark/light theme; vendored Alpine.js, Chart.js and font; professional fintech look (consistent spacing scale, neutral palette with one accent colour, KPI cards, sortable tables, empty/loading/error states). API tests + UI smoke tests. Then run `make serve`, open the browser, take screenshots of every page into docs/screenshots/ and show them to me.
```

## PHASE 9 — Docs, final audit, defense (skills: submission-writer, defense-prep)

```
Phase 9.
1. README.md: one-line pitch, screenshots, Mermaid architecture + data-flow diagram, quick start (`make run` first, then `make serve`), input formats and the canonical schema table with aliases, CLI and API examples, repo map, testing strategy, limitations.
2. SUBMISSION.md in the exact 8-section template, ≤ 800 words (print the count), numbers only from benchmarks/*.json; Section 8 summarised from docs/AI_AUDIT_LOG.md (real entries only).
3. Act as a strict Yubi reviewer on a fresh clone: run `make run` in Docker and time it; check every mandate (layout, pinning, one command, invariants, no hardcoding, no network, ≤ 800 words); feed it the chaos files and a hand-made weird CSV with extra columns; list and fix any failure.
4. Write docs/DEFENSE_NOTES.md and quiz me with 10 questions, one at a time, including two live-change drills (add a new day-count convention; add a new input alias/format).
```
