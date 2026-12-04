"""Seeded synthetic market quotes with bid/ask spreads, noise, stale flags, and yields."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np

from bondsmith.curves.zspread import price_off_curve
from bondsmith.domain.enums import CouponType, QuoteType
from bondsmith.domain.models import Curve, Quote, TermSheet
from bondsmith.sim.spreads import rating_spread_bps


def generate_quotes(
    bonds: Sequence[TermSheet],
    curve: Curve,
    *,
    as_of_date: date,
    seed: int = 42,
) -> list[Quote]:
    """Price each bond off the simulated curve + credit spread and emit noisy/stale/yield quotes."""
    rng = np.random.Generator(np.random.PCG64(seed + 101))
    quotes: list[Quote] = []

    for idx, bond in enumerate(bonds):
        settle = as_of_date if as_of_date <= bond.maturity_date else bond.maturity_date
        if settle < bond.issue_date:
            settle = bond.issue_date

        spread_bps = rating_spread_bps(bond.rating, rng=rng)
        res = price_off_curve(bond, settle, curve, spread_bps=spread_bps)

        is_stale = bool(rng.random() < 0.10)
        noise_scale = 0.25 if is_stale else 0.04
        px_noise = float(rng.normal(0.0, noise_scale))
        half_ba = float(rng.uniform(0.08, 0.25) if is_stale else rng.uniform(0.01, 0.06))

        # T-bills and ~25% of fixed bonds quoted in yield; remainder quoted in clean price
        quote_in_yield = bond.coupon_type == CouponType.TBILL_DISCOUNT or (idx % 4 == 0)
        if quote_in_yield:
            y_noise = float(rng.normal(0.0, 0.0008 if is_stale else 0.0002))
            q_yld = max(0.0001, res.ytm + y_noise)
            ba_y = half_ba * 0.0005
            quotes.append(
                Quote(
                    bond_id=bond.bond_id,
                    settlement_date=settle,
                    quote_type=QuoteType.YIELD,
                    yield_rate=round(q_yld, 6),
                    bid=round(max(0.0001, q_yld - ba_y), 6),
                    ask=round(q_yld + ba_y, 6),
                    is_stale=is_stale,
                )
            )
        else:
            q_clean = max(1.0, res.clean_price + px_noise)
            bid_px = max(0.5, round(q_clean - half_ba, 6))
            ask_px = round(q_clean + half_ba, 6)
            if ask_px < bid_px:
                ask_px = bid_px
            quotes.append(
                Quote(
                    bond_id=bond.bond_id,
                    settlement_date=settle,
                    quote_type=QuoteType.CLEAN_PRICE,
                    clean_price=round(q_clean, 6),
                    bid=bid_px,
                    ask=ask_px,
                    is_stale=is_stale,
                )
            )

    return quotes
