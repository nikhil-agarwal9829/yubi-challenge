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
| Windows + Docker Desktop (`29.10.1`) | Phase 7 (`bondsmith:test`, pre-warmed Numba, 10k quick bench, backend-invariant hash) | `mingw32-make run` (Git Bash) | `40.2` (`101.7` wheel sync) | Phase 7 commit | Exit `0`; 256 passed (`27.99s` pytest), 1 skipped, 1216 priced (`920b1cdd...`), Numba 10k risk `4.09M/s` (`23.2x`) |

### Cross-Platform Determinism Verification

- **Linux (`ubuntu-latest` GitHub Actions `evaluator.yml` & `docker run --network=none`)** and **Windows 11 + Docker Desktop (`mingw32-make run`)** independently verified bit-identical `output_sha256` (`85b8d436...` on Phase 4 `007dbf9`; `d525dfa8...` on Phase 5 `56077ec`; `56906615...` on Phase 5 fix / Phase 6 `b03ab73`; and `920b1cdddf371b59f2562d32d25a83d12c7c1470bea6e1925de0754695fc50f78` across all three backends `scalar`, `numpy`, and `numba` in Phase 7).
