# Bondsmith `make run` Wall-Clock Timings & Image Sizes

Target mandate: one-command `make run` completes end-to-end in `< 180 s` (`<= 170 s` enforced in Evaluator CI).

## `bondsmith:test` Image Size Comparison (`test`/`lint` group split)

| Variant | `uv sync` Flags in `test` Stage | Docker Image Size | Exact Bytes | Delta |
|---|---|---|---|---|
| Before split (single `dev` group) | `uv sync --frozen` | `1.47 GB` | `1,467,223,289` | — |
| After split (`test` + `lint` groups) | `uv sync --frozen --no-default-groups --group test` | `1.24 GB` | `1,238,526,291` | `-228,697,000` (`-15.6%`) |

## Wall-Clock Timings

| Environment | Build Type | Command | Wall-Clock (s) | Commit SHA | Notes |
|---|---|---|---|---|---|
| GitHub Actions (`ubuntu-latest`) | Cold (no cache) | `time make run` | *Pending green run on group split* | *Pending* | Run `47313070087` (`7623000`) passed; re-measuring after `test`/`lint` split |
| Windows + Docker Desktop (`29.10.1`) | Cold (empty Docker cache, pre-split) | `mingw32-make run` (Git Bash) | `272` | `7623000` | Exit `0`; includes initial `python:3.11-slim` + `uv` base pulls over local ISP |
| Windows + Docker Desktop (`29.10.1`) | Cold (`--no-cache`, post-split) | `docker build --no-cache --target test ... && docker run --rm bondsmith:test` | `144` | Group-split commit | Exit `0`; `builder` 90.6 s + `test` 21.8 s (base images already pulled) |
| Windows + Docker Desktop (`29.10.1`) | Warm (cached layers, post-split) | `mingw32-make run` (Git Bash) | `7` | Group-split commit | Exit `0`; container `bondsmith run` + quick `pytest` + quick bench |
