# Bondsmith `make run` Wall-Clock Timings & Image Sizes

Target mandate: one-command `make run` completes end-to-end in `< 180 s` (`<= 170 s` enforced in Evaluator CI).

## `bondsmith:test` Image Size Progression

| Variant | Optimization | Docker Image Size | Exact Bytes | Cumulative Delta |
|---|---|---|---|---|
| Baseline (single `dev` group + `chown -R /app`) | — | `1.47 GB` | `1,467,223,289` | — |
| Split `test` + `lint` uv groups | `--no-default-groups --group test` | `1.24 GB` | `1,238,526,291` | `-228.7 MB` (`-15.6%`) |
| Non-recursive `chown` (no `.venv` layer duplication) | `chown bondsmith:bondsmith /app ...` | `764 MB` | `763,576,026` | `-703.6 MB` (`-48.0%`) |

## Wall-Clock Timings

| Environment | Build Type | Command | Wall-Clock (s) | Commit SHA | Notes |
|---|---|---|---|---|---|
| GitHub Actions (`ubuntu-latest`) | Cold (no cache) | `time make run` | *Pending Phase 2 follow-up CI run* | *Pending* | `f71eaf1` passed green on runs `47315108624` / `47315108599` |
| Windows + Docker Desktop (`29.10.1`) | Cold (empty cache, pre-split) | `mingw32-make run` (Git Bash) | `272` | `7623000` | Exit `0`; includes initial base image pulls |
| Windows + Docker Desktop (`29.10.1`) | Cold (`--no-cache`, post-split) | `docker build --no-cache --target test ... && docker run --rm bondsmith:test` | `144` | `f71eaf1` | Exit `0`; `builder` 90.6 s + `test` 21.8 s |
| Windows + Docker Desktop (`29.10.1`) | Cold (`--no-cache`, non-recursive `chown`) | `docker build --no-cache --target test ... && docker run --rm bondsmith:test` | `194` | Phase 2 review commit | Exit `0`; `chown` 0.2 s (was 4.3 s), export 9.4 s; 143.3 s was ISP wheel download |
| Windows + Docker Desktop (`29.10.1`) | Warm (cached layers, non-recursive `chown`) | `mingw32-make run` (Git Bash) | `6` | Phase 2 review commit | Exit `0`; 51 tests + quick bench inside `bondsmith:test` |
| Windows + Docker Desktop (`29.10.1`) | Phase 3 rebuild (`bondsmith:test`, incl. `test` group sync) | `mingw32-make run` (Git Bash) | `42.7` | Phase 3 pre-commit | Exit `0`; 68 passed, 1 skipped, 6 sample bonds priced (`6301f865...`) |
| Windows + Docker Desktop (`29.10.1`) | Phase 4 rebuild (`bondsmith:test`, incl. simulated 1k + chaos) | `mingw32-make run` (Git Bash) | `43.7` | Phase 4 pre-commit | Exit `0`; 83 passed, 1 skipped, 1216 sample/chaos bonds priced (`85b8d436...`), 21 quarantined |
| Windows + Docker Desktop (`29.10.1`) | Phase 5 rebuild (`bondsmith:test`, LF-only writers, demand + scenarios) | `mingw32-make run` (Git Bash) | `88.2` | `56077ec` | Exit `0`; 201 passed, 1 skipped, 1216 priced (`d525dfa8...`), `59.8s` wheel download |
| Windows + Docker Desktop (`29.10.1`) | Phase 5 review fix (`bondsmith:test`, economic arc/PCHIP point elasticity, `GOI_2036_730`) | `mingw32-make run` (Git Bash) | `84.4` | `1eaf1d2` | Exit `0`; 204 passed, 1 skipped, 1216 priced (`56906615...`), `51.1s` wheel download |
| Windows + Docker Desktop (`29.10.1`) | Phase 6 (`bondsmith:test`, metamorphic, fuzz, 500-bond Decimal, 2-proc determinism, 92% cov) | `mingw32-make run` (Git Bash) | `92.2` | `b03ab73` | Exit `0`; 250 passed, 1 skipped, 1216 priced (`56906615...`), `54.0s` wheel download |
| Windows + Docker Desktop (`29.10.1`) | Phase 7 (`bondsmith:test`, pre-warmed Numba, 10k quick bench, backend-invariant hash) | `mingw32-make run` (Git Bash) | `40.2` (`101.7` wheel sync) | `0b1a1ab` | Exit `0`; 256 passed (`27.99s` pytest), 1 skipped, 1216 priced (`920b1cdd...`), Numba 10k risk `4.09M/s` (`23.2x`) |
| Windows + Docker Desktop (`29.10.1`) | Phase 7 review (`bondsmith:test`, cold E2E quick-bench, sub-30s container pytest) | `mingw32-make run` | `50.61` (`~66` incl. 15.5s wheel sync) | `ef9e79a` | Exit `0`; `29.31s` container pytest (`257` passed, `1` skipped), `1216` priced (`920b1cdd...`) |
| Windows + Docker Desktop (`29.10.1`) | Phase 7 smoke-bench (`2k` numba 1-rep + lazy CLI + parallel determinism) | `mingw32-make run` | `66.64` (`21.99` container run + `44.65` rebuild) | `4dab03e` | `0.29s` ingest, `1.27s` pricing, `19.61s` pytest, `0.83s` 2k smoke bench (`7,807/s` E2E, `4.07M-4.39M/s` kernel) |
| GitHub Actions (`ubuntu-latest`) | Cold CI (`evaluator.yml` `plain-docker-oneliner` & `evaluator-run`) | `make run` + offline holdout | `63` (`plain-docker-oneliner`) / `93` (`evaluator-run`) | `4dab03e` | `status=Success`, total `evaluator-run = 93s <= 100s` target (down from `147s`); `full-proof` = `53s` |
| Windows + Docker Desktop (`29.10.1`) | Phase 8 review (`bondsmith:test`, API/UI + full parity artifact preserved) | `mingw32-make run` | `111.18` (`104.04` build+run; `36.18` container run) | `d2dc1bd` | Exit `0`; `267` passed, `1` skipped (`test_repo_pins_valid`), `1216` priced (`920b1cdd...`) |
| GitHub Actions (`ubuntu-latest`) | Cold CI (`evaluator.yml` & `ci.yml` on `d2dc1bd`) | `make run` + offline holdout | `62.0` (`plain-docker-oneliner`) / `92.0` (`evaluator-run`) | `d2dc1bd` | `evaluator.yml` (`47512903098`) `1m 36s`; `ci.yml` (`47512903082`): `docker` `83.0s`, `full-proof` `54.0s`, `quality` `5m 48s` |

## Per-Stage Timing Breakdown (`make run`)

| Environment | Docker Build (s) | Data Load / Ingest (s) | Pricing Run (s) | Quick Pytest (s) | Smoke Bench `2k` (s) | Container Total (s) | End-to-End Total (s) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Windows Host + Docker Desktop (Phase 7 `4dab03e`, cached layers) | `44.65` | `0.29` | `1.27` | `19.61` | `0.83` | `21.99` | `66.64` |
| Windows Host + Docker Desktop (Phase 8 `d2dc1bd`, `test` rebuild + `httpx`/`fastapi`) | `67.86` | `0.53` | `2.29` | `31.74` | `1.62` | `36.18` | `104.04` (`111.18` wall) |
| GitHub Actions (`ubuntu-latest`, cold no-cache `d2dc1bd`) | `~41` | — | — | — | — | — | `62.0` (`plain-docker-oneliner`) / `92.0` (`evaluator-run`) |

## Linux Docker Container Quick-Bench (`10k` Bonds, `bondsmith:test`, `x86_64`)

Separate Linux container environment table (never mixed with `Windows Host (AMD64)` tables in [RESULTS.md](../benchmarks/RESULTS.md)). All metrics captured inside `docker run --rm bondsmith:test` (`Quick` mode, `repeats=3`, pre-warmed Numba cache):

| Suite Tier | Operation / Portfolio | Backend | Median Throughput | Median Duration | Speedup vs Scalar |
|---|---|---|---:|---:|---:|
| End-to-End Cold (`use_cache=False`) | Heterogeneous `10,000` | `scalar` | `8,996 bonds/s` | `1.1116 s` | `1.0x` |
| End-to-End Cold (`use_cache=False`) | Heterogeneous `10,000` | `numpy` | `9,027 bonds/s` | `1.1078 s` | `1.0x` |
| End-to-End Cold (`use_cache=False`) | Heterogeneous `10,000` | `numba` | `8,898 bonds/s` | `1.1239 s` | `1.0x` |
| Kernel (Warm SoA Schedule) | `price` (`10,000`) | `scalar` | `470,662 bonds/s` | — | `1.0x` |
| Kernel (Warm SoA Schedule) | `price` (`10,000`) | `numpy` | `722,635 bonds/s` | — | `1.5x` |
| Kernel (Warm SoA Schedule) | `price` (`10,000`) | `numba` | `4,815,345 bonds/s` | — | `10.2x` |
| Kernel (Warm SoA Schedule) | `ytm` (`10,000`) | `scalar` | `65,621 bonds/s` | — | `1.0x` |
| Kernel (Warm SoA Schedule) | `ytm` (`10,000`) | `numpy` | `98,338 bonds/s` | — | `1.5x` |
| Kernel (Warm SoA Schedule) | `ytm` (`10,000`) | `numba` | `501,580 bonds/s` | — | `7.6x` |
| Kernel (Warm SoA Schedule) | `risk` (`10,000`, `risk >= price`) | `scalar` | `197,130 bonds/s` | — | `1.0x` |
| Kernel (Warm SoA Schedule) | `risk` (`10,000`, `risk >= price`) | `numpy` | `507,042 bonds/s` | — | `2.6x` |
| Kernel (Warm SoA Schedule) | `risk` (`10,000`, `risk >= price`) | `numba` | `4,638,836 bonds/s` | — | `23.5x` |

### Cross-Platform Determinism Verification

- **Linux (`ubuntu-latest` GitHub Actions `evaluator.yml` & `docker run --network=none`)** and **Windows 11 + Docker Desktop (`mingw32-make run`)** independently verified bit-identical `output_sha256` (`85b8d436...` on Phase 4 `007dbf9`; `d525dfa8...` on Phase 5 `56077ec`; `56906615...` on Phase 5 fix / Phase 6 `b03ab73`; `920b1cdd...` in Phase 7–9 pre-fallback; and `7b5c3d226861cde1ec1f99d9dbaf1447ceac743d0acc8d665ca1f0440a0e87cc` after enabling curve-file priority for unquoted sample bonds in `runner.py`).
