# AGENTS.md — Project Rules (always apply)

Project: **Yubi Engineering Campus Challenge — Problem 1: High-Precision Bond Pricing Engine**
Engine codename: **Bondsmith**
Task text: "Construct a deterministic, high-throughput bond pricing engine that handles market data, complex term-sheet conventions, day-count fractions, cash-flow schedules, price elasticity of demand."
Hard deadline: **Sunday 5:00 PM IST**. Code freeze target: **Sunday 3:00 PM IST**.

## Marks (optimise for these, in this order)
1. Correctness & System Invariants — 35% (stress, unseen inputs, edge cases, never violate safety bounds)
2. Software Engineering Rigor — 25% (modular, reproducible, documented, tested)
3. Performance & Quantitative Depth — 20% (latency/throughput, statistically validated)
4. Live Technical Defense — 20% (explain and change the system live)

## Non-negotiable mandates (breaking any = disqualification)
1. **One command** builds and runs end-to-end on sample data in **< 3 minutes**: `make run`.
2. **Strict pinning.** Python 3.11 + `uv`; commit `pyproject.toml` and `uv.lock`; all deps `==` pinned; Docker base image pinned by tag AND digest. `uv sync --frozen` in Docker.
3. **Invariant tests** proving core properties.
4. **No hardcoding / lookup tables / overfitting.** Must work on unseen files, schemas, bonds, dates, yields.
5. Layout:
   ```
   README.md  SUBMISSION.md  Dockerfile  .dockerignore  Makefile  pyproject.toml  uv.lock
   src/bondsmith/
     domain/        # canonical pydantic models: Bond, Quote, Curve, BidBook, Result
     ingest/        # readers (csv/json/jsonl/yaml/xlsx), schema mapping, normalisation, ingestion report
     conventions/   # day counts, business-day rules, calendars, presets (registry/plugins)
     schedule/      # cash-flow schedule generation
     pricing/       # price, accrued, YTM, risk; backends: scalar / numpy / numba
     curves/        # par-curve bootstrap, interpolation, Z-spread, Nelson-Siegel-Svensson
     demand/        # bid book, price elasticity of demand, clearing yield
     sim/           # seeded synthetic market data + messy-file generator + stress scenarios
     api/           # FastAPI app
     web/           # static UI (no build step) served by FastAPI
     cli.py
   tests/  benchmarks/  data/sample/  data/reference/  docs/  scripts/
   ```

## Engineering rules
- **Plan first.** Each phase: produce an implementation-plan artifact, wait for approval, then code.
- Typed, small, pure functions; `mypy --strict` and `ruff` clean.
- Core math never touches raw input. Flow is always: **raw file → ingest → canonical model → engine → result**.
- Every convention/format/preset is a registered plugin (one class + one test to add).
- Validation via pydantic v2. Bad rows are **quarantined with reasons**, never crash the batch, never produce silent NaN.
- Deterministic: same input → bit-identical output. Seeds fixed everywhere.
- Docstrings state the formula and cite a reference (ICMA, ISDA 2006, SEBI/RBI/FIMMDA, QuantLib docs).

## Verification rules
- After every module run `make test` and show real output. Never claim a pass without running.
- Numbers in README/SUBMISSION must come from `benchmarks/*.json` or test reports.
- When a test exposes a bug in code YOU generated: append to `docs/AI_AUDIT_LOG.md` (what, how caught, root cause, fix, regression test). Never delete entries.
- End of each phase: run `make run` in Docker and report wall-clock time.

## Do not
- No QuantLib in `src/` (test-only oracle).
- No network calls at runtime or in `make run` (vendor all JS/CSS/fonts/calendars locally).
- No Node build step (keeps the Docker build inside 3 minutes).
- No features outside the current phase. No secrets in the repo. No pushes after Sunday 5:00 PM IST.
