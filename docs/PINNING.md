# Dependency & Container Pinning Audit

Every build artifact, container image, GitHub Action, Python runtime, and package dependency in Bondsmith is strictly pinned and verified automatically by `scripts/check_pins.py` (enforced both in CI and `tests/unit/test_check_pins.py`).

## Container Base & Tooling Images

| Artifact | Pinned Reference | Purpose |
|---|---|---|
| Base OS / Python Image | `python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34` | Multi-arch (`amd64` + `arm64`) Debian slim runtime with CPython 3.11 |
| `uv` Binary Image | `ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb` | Copies `/uv` and `/uvx` directly without `pip` or unpinned installers |
| Dockerfile Frontend | *None* (`# syntax=` omitted) | Avoids pulling unpinned BuildKit frontend images |
| OS Packages (`apt-get`) | *None* | Zero OS packages installed via `apt-get` |

## GitHub Actions (40-char Commit SHA Pins, Node 24)

| Action | Tag | Pinned Commit SHA |
|---|---|---|
| `actions/checkout` | `v7.0.1` | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | `v7.1.0` | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `actions/upload-artifact` | `v7.0.2` | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |

## Runtime Environment Determinism Controls

| Setting | Value | Reason |
|---|---|---|
| `UV_PYTHON_DOWNLOADS` | `never` | Prevents `uv` from fetching standalone Python builds over the network |
| `UV_PYTHON` | `/usr/local/bin/python3.11` | Binds `uv` strictly to the base image's system Python 3.11 |
| `PYTHONHASHSEED` | `0` | Deterministic dict/set iteration order across processes |
| `NUMBA_CACHE_DIR` | `/home/bondsmith/.cache/numba` | Non-root writable Numba cache pre-warmed during image build |

## Build System & Python Packages (`pyproject.toml` + `uv.lock`)

- **Build backend:** `hatchling==1.33.0`
- **Python constraint:** `>=3.11,<3.12`
- **Drift guard:** CI executes `uv lock --check` and `uv sync --frozen`.

### Pinned Runtime Dependencies

| Package | Pinned Version |
|---|---|
| `numpy` | `==2.4.6` |
| `numba` | `==0.68.1` |
| `pydantic` | `==2.14.4` |
| `pyyaml` | `==6.0.4` |
| `openpyxl` | `==3.1.5` |
| `fastapi` | `==0.165.1` |
| `uvicorn` | `==0.55.0` |
| `python-multipart` | `==0.0.34` |
| `typer` | `==0.29.3` |
| `rich` | `==15.0.0` |
| `orjson` | `==3.13.0` |
| `rapidfuzz` | `==3.14.7` |

### Pinned `test` Dependency Group (Test Stage & CI)

| Package | Pinned Version |
|---|---|
| `pytest` | `==9.2.0` |
| `pytest-cov` | `==7.1.0` |
| `hypothesis` | `==6.170.28` |
| `QuantLib` | `==1.44` |
| `httpx` | `==0.29.0` |

### Pinned `lint` Dependency Group (Local Dev & CI Quality Job Only)

| Package | Pinned Version |
|---|---|
| `mypy` | `==2.4.1` |
| `ruff` | `==0.17.6` |
| `types-PyYAML` | `==6.0.12.20261122` |
| `types-openpyxl` | `==3.1.5.20261204` |

`[tool.uv] default-groups = ["test", "lint"]` installs both groups for local dev and CI quality checks; Docker `builder`/`runtime` runs `uv sync --frozen --no-default-groups` and Docker `test` runs `uv sync --frozen --no-default-groups --group test`. All transitive dependencies and wheel/sdist SHA-256 hashes are frozen in `uv.lock`.
