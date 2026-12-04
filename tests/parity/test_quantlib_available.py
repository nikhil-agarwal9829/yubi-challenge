"""QuantLib oracle availability check (skips gracefully if absent)."""

from __future__ import annotations

import pytest


def test_quantlib_oracle_importable() -> None:
    """Parity oracle loads via pytest.importorskip without breaking minimal envs."""
    ql = pytest.importorskip("QuantLib")
    assert hasattr(ql, "Date")
