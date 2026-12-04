# Bondsmith `make run` Wall-Clock Timings

Target mandate: one-command `make run` completes end-to-end in `< 180 s` (`<= 170 s` enforced in Evaluator CI).

| Environment | Build Type | Command | Wall-Clock (s) | Commit SHA | Notes |
|---|---|---|---|---|---|
| GitHub Actions (`ubuntu-latest`) | Cold (no cache) | `time make run` | *Pending green run* | *Pending* | Will be filled from `evaluator-run-log` artifact once green |
| Windows + Docker Desktop (`29.10.1`) | Cold (empty Docker cache) | `mingw32-make run` (Git Bash) | `272` | Pre-commit working tree (same Dockerfile as this commit) | Exit `0`; includes cold `python:3.11-slim` + `uv` + wheel pulls over local ISP (`builder` 99.2 s, `test` 67.9 s) |
| Windows + Docker Desktop (`29.10.1`) | Warm (cached Docker layers) | `mingw32-make run` (Git Bash) | `8` | Pre-commit working tree (same Dockerfile as this commit) | Exit `0`; container `bondsmith run` + quick `pytest` + quick bench |
