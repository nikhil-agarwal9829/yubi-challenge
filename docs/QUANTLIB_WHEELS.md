# QuantLib Wheel & Multi-Architecture Verification

Verified against PyPI JSON API (`https://pypi.org/pypi/QuantLib/json`) for `QuantLib==1.44`:

- **Version pinned:** `QuantLib==1.44` (dev-only dependency; never imported in `src/bondsmith/`)
- **ABI / Python 3.11 support:** `cp39-abi3` Stable ABI wheels (compatible with CPython 3.9–3.13+, including Python 3.11)
- **Verified `manylinux` wheels for both architectures:**
  - `x86_64`: `quantlib-1.44-cp39-abi3-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl`
  - `aarch64`: `quantlib-1.44-cp39-abi3-manylinux_2_24_aarch64.manylinux_2_28_aarch64.whl`
- **Verified additional platforms:**
  - `win_amd64`: `quantlib-1.44-cp39-abi3-win_amd64.whl`
  - `macosx_11_0_arm64` / `macosx_10_13_x86_64`

Parity tests in `tests/parity/` guard QuantLib imports with `pytest.importorskip("QuantLib")` so environments or builds without the dev oracle never fail.
