"""Seeded primary-issuance investor bid-book generator."""

from __future__ import annotations

import numpy as np

from bondsmith.domain.models import Bid


def generate_bidbook(
    *,
    issue_id: str = "GOI_2036_730",
    n_bids: int = 80,
    fair_yield: float = 0.0730,
    seed: int = 42,
) -> list[Bid]:
    """Generate investor bids with reservation yields around fair_yield and lognormal qty."""
    rng = np.random.Generator(np.random.PCG64(seed + 202))
    bids: list[Bid] = []

    for idx in range(n_bids):
        # Reservation yields spread symmetrically with mild demand tail (-25 bp .. +45 bp)
        res_yield = max(0.005, fair_yield + float(rng.normal(0.0004, 0.0014)))
        qty = float(round(np.exp(rng.normal(math_mu := 3.2, 0.75)) * 10.0, 2))
        _ = math_mu
        bids.append(
            Bid(
                issue_id=issue_id,
                investor_id=f"INV-{idx + 1:03d}",
                bid_yield=round(res_yield, 6),
                quantity=max(10.0, qty),
            )
        )
    return bids
