"""Credit spread model by rating bucket plus seeded issuer noise."""

from __future__ import annotations

import numpy as np

# Synthetic illustrative credit spread anchors over sovereign curve (in basis points)
BASE_RATING_SPREAD_BPS: dict[str, float] = {
    "SOV": 0.0,
    "AAA": 42.0,
    "AA+": 78.0,
    "AA": 115.0,
    "AA-": 152.0,
    "A+": 205.0,
    "A": 255.0,
    "BBB+": 335.0,
    "BBB": 420.0,
    "NR": 180.0,
}


def rating_spread_bps(
    rating: str | None,
    *,
    rng: np.random.Generator | None = None,
    stress_multiplier: float = 1.0,
) -> float:
    """Return synthetic credit spread (bps) for a rating bucket with optional jitter and stress."""
    key = (rating or "SOV").strip().upper()
    base = BASE_RATING_SPREAD_BPS.get(key, BASE_RATING_SPREAD_BPS["NR"])
    if key == "SOV":
        return 0.0
    jitter = float(rng.normal(0.0, max(4.0, base * 0.08))) if rng is not None else 0.0
    return max(5.0, (base + jitter) * stress_multiplier)
