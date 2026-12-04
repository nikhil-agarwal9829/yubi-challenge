"""Microeconomic price elasticity of demand on investor bid books.

Note on the two senses of "price elasticity" in Bondsmith:
1. Yield sensitivity (`bondsmith.pricing.risk`): yield elasticity E_y = (dP/P)/(dy/y) = -D_mod * y,
   measuring bond valuation percentage response to yield changes.
2. Price elasticity of demand (this module): E_d = (% delta Q) / (% delta P) <= 0 on a bid book,
   measuring investor aggregate quantity sensitivity to issue price (positive wrt yield).
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from bondsmith.domain.models import DemandPoint


def midpoint_arc_elasticity(
    demand_curve: Sequence[DemandPoint],
    *,
    p_ref: float | None = None,
) -> float | None:
    """Compute midpoint arc price elasticity of demand E_d = ((dQ/Q_mid) / (dP/P_mid)).

    Evaluates across the active interior demand bracket around `p_ref` (or the 25%-75%
    cumulative quantity span) whenever both price and quantity strictly vary.
    Returns None if fewer than 2 distinct prices or zero quantity variation exist.
    """
    if len(demand_curve) < 2:
        return None

    # demand_curve is ordered ascending in price, non-increasing in cumulative_quantity
    pts = sorted(demand_curve, key=lambda pt: pt.price)
    if pts[0].price >= pts[-1].price - 1e-12:
        return None

    lo_idx = 0
    hi_idx = len(pts) - 1

    if p_ref is not None and len(pts) >= 4:
        # Pick symmetric window around p_ref where Q strictly changes
        nearest = min(range(len(pts)), key=lambda i: abs(pts[i].price - p_ref))
        lo_idx = max(0, nearest - max(1, len(pts) // 4))
        hi_idx = min(len(pts) - 1, nearest + max(1, len(pts) // 4))
        while lo_idx > 0 and abs(pts[lo_idx].price - pts[hi_idx].price) < 1e-9:
            lo_idx -= 1
        while hi_idx < len(pts) - 1 and abs(pts[lo_idx].price - pts[hi_idx].price) < 1e-9:
            hi_idx += 1

    p1, q1 = pts[lo_idx].price, pts[lo_idx].cumulative_quantity
    p2, q2 = pts[hi_idx].price, pts[hi_idx].cumulative_quantity

    if abs(p2 - p1) <= 1e-12 or (q1 + q2) <= 0.0:
        p1, q1 = pts[0].price, pts[0].cumulative_quantity
        p2, q2 = pts[-1].price, pts[-1].cumulative_quantity

    if abs(p2 - p1) <= 1e-12 or abs(q2 - q1) <= 1e-12:
        return 0.0 if abs(p2 - p1) > 1e-12 else None

    pct_q = (q2 - q1) / (0.5 * (q1 + q2))
    pct_p = (p2 - p1) / (0.5 * (p1 + p2))
    return float(pct_q / pct_p)


def point_elasticity(
    demand_curve: Sequence[DemandPoint],
    *,
    target_price: float | None = None,
) -> float | None:
    """Compute point price elasticity d(ln Q) / d(ln P) on a smooth monotone log-log demand fit.

    Fits ln Q(P) = a + b * ln P (or weighted local log-linear fit when >= 4 distinct points)
    enforcing non-positive slope b <= 0 consistent with downward-sloping demand.
    """
    active = [pt for pt in demand_curve if pt.cumulative_quantity > 0.0 and pt.price > 0.0]
    if len(active) < 2:
        return None

    prices = np.asarray([pt.price for pt in active], dtype=np.float64)
    qtys = np.asarray([pt.cumulative_quantity for pt in active], dtype=np.float64)
    if float(np.max(prices) - np.min(prices)) <= 1e-12:
        return None

    log_p = np.log(prices)
    log_q = np.log(qtys)

    # Local Gaussian kernel weighting centered at target_price if given (bandwidth = range / 2)
    if target_price is not None and target_price > 0.0 and len(active) >= 4:
        lp0 = math.log(target_price)
        span = max(1e-4, 0.45 * float(np.max(log_p) - np.min(log_p)))
        w = np.exp(-0.5 * ((log_p - lp0) / span) ** 2)
    else:
        w = np.ones_like(log_p)

    w_sum = float(np.sum(w))
    lp_mean = float(np.sum(w * log_p) / w_sum)
    lq_mean = float(np.sum(w * log_q) / w_sum)
    denom = float(np.sum(w * (log_p - lp_mean) ** 2))
    if denom <= 1e-15:
        return 0.0
    slope = float(np.sum(w * (log_p - lp_mean) * (log_q - lq_mean)) / denom)
    return min(0.0, slope)
