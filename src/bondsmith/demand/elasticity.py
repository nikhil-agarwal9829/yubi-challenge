"""Microeconomic price elasticity of demand on investor bid books.

Note on the two senses of "price elasticity" in Bondsmith:
1. Yield sensitivity (`bondsmith.pricing.risk`): yield elasticity E_y = (dP/P)/(dy/y) = -D_mod * y,
   measuring bond valuation percentage response to yield changes.
2. Price elasticity of demand (this module): E_d = (% delta Q) / (% delta P) <= 0 on a bid book,
   measuring investor aggregate quantity sensitivity to issue price (positive wrt yield).

Methodology:
- Arc elasticity uses an explicit economic yield window (±window_bps, default ±10 bp) around
  the reference/clearing yield, mapped to clean prices [P(y + w), P(y - w)] with `price_bond`
  (or an explicit relative price window when only price bids exist), never bid index counts.
- Point elasticity fits a Gaussian local-linear smoother across the price range, projects to
  a non-increasing schedule via Pool Adjacent Violators Algorithm (PAVA), interpolates with
  Fritsch-Carlson monotone piecewise cubic Hermite splines (PCHIP), and evaluates
  E_d = (dQ/dP) * (P / Q) at `target_price`. Exact linear demand Q = a - bP is preserved
  without bias because local linear regression and PCHIP both reproduce affine functions.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np
from numpy.typing import NDArray

from bondsmith.domain.models import DemandPoint, TermSheet
from bondsmith.pricing import price_bond


def _sorted_curve_arrays(
    demand_curve: Sequence[DemandPoint],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    pts = sorted(demand_curve, key=lambda pt: pt.price)
    xs = np.asarray([pt.price for pt in pts], dtype=np.float64)
    ys = np.asarray([pt.cumulative_quantity for pt in pts], dtype=np.float64)
    return xs, ys


def _eval_demand_at_price(
    xs: NDArray[np.float64],
    ys: NDArray[np.float64],
    price: float,
) -> float:
    """Evaluate piecewise-linear non-increasing cumulative demand Q(P)."""
    return float(np.interp(price, xs, ys))


def _antitonic_pava(y: NDArray[np.float64]) -> NDArray[np.float64]:
    """Antitonic Pool Adjacent Violators Algorithm: non-increasing z_0 >= z_1 >= ... >= z_{n-1}."""
    blocks: list[list[float | int]] = []
    for v in -y:
        blocks.append([float(v), 1])
        while len(blocks) >= 2 and (float(blocks[-2][0]) / int(blocks[-2][1])) > (
            float(blocks[-1][0]) / int(blocks[-1][1])
        ):
            right = blocks.pop()
            blocks[-1][0] = float(blocks[-1][0]) + float(right[0])
            blocks[-1][1] = int(blocks[-1][1]) + int(right[1])
    out = np.empty_like(y, dtype=np.float64)
    idx = 0
    for total_neg, count in blocks:
        cnt = int(count)
        out[idx : idx + cnt] = -(float(total_neg) / cnt)
        idx += cnt
    return out


def _pchip_edge_slope(h0: float, h1: float, d0: float, d1: float) -> float:
    s = ((2.0 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
    if s * d0 <= 0.0:
        return 0.0
    if np.sign(d0) != np.sign(d1) and abs(s) > abs(3.0 * d0):
        return 3.0 * d0
    if abs(s) > abs(3.0 * d0):
        return 3.0 * d0
    return s


def _pchip_slopes(x: NDArray[np.float64], y: NDArray[np.float64]) -> NDArray[np.float64]:
    """Compute Fritsch-Carlson (1980) monotone piecewise cubic Hermite derivatives."""
    n = len(x)
    h = np.diff(x)
    delta = np.diff(y) / np.where(h > 0.0, h, 1e-12)
    d = np.zeros(n, dtype=np.float64)
    if n == 2:
        d[0] = delta[0]
        d[1] = delta[0]
        return d

    for k in range(1, n - 1):
        if delta[k - 1] * delta[k] > 0.0:
            w1 = 2.0 * h[k] + h[k - 1]
            w2 = h[k] + 2.0 * h[k - 1]
            d[k] = (w1 + w2) / (w1 / delta[k - 1] + w2 / delta[k])
        else:
            d[k] = 0.0

    d[0] = float(_pchip_edge_slope(float(h[0]), float(h[1]), float(delta[0]), float(delta[1])))
    d[-1] = float(_pchip_edge_slope(float(h[-1]), float(h[-2]), float(delta[-1]), float(delta[-2])))
    return d


def _eval_pchip(
    x: NDArray[np.float64],
    y: NDArray[np.float64],
    d: NDArray[np.float64],
    xq: float,
) -> tuple[float, float]:
    """Evaluate monotone PCHIP (Q(xq), dQ/dP(xq))."""
    if xq <= x[0]:
        return float(y[0]), float(d[0])
    if xq >= x[-1]:
        return float(y[-1]), float(d[-1])

    k = int(np.searchsorted(x, xq, side="right")) - 1
    k = min(max(k, 0), len(x) - 2)
    hk = float(x[k + 1] - x[k])
    if hk <= 1e-15:
        return float(y[k]), float(d[k])

    t = (xq - float(x[k])) / hk
    t2 = t * t
    t3 = t2 * t
    val = (
        (2.0 * t3 - 3.0 * t2 + 1.0) * float(y[k])
        + (t3 - 2.0 * t2 + t) * hk * float(d[k])
        + (-2.0 * t3 + 3.0 * t2) * float(y[k + 1])
        + (t3 - t2) * hk * float(d[k + 1])
    )
    slope = (
        ((6.0 * t2 - 6.0 * t) / hk) * (float(y[k]) - float(y[k + 1]))
        + (3.0 * t2 - 4.0 * t + 1.0) * float(d[k])
        + (3.0 * t2 - 2.0 * t) * float(d[k + 1])
    )
    return float(val), float(slope)


def compute_price_window(
    demand_curve: Sequence[DemandPoint],
    *,
    p_ref: float | None = None,
    y_ref: float | None = None,
    bond: TermSheet | None = None,
    settlement_date: date | None = None,
    window_bps: float = 10.0,
    price_window_pct: float | None = None,
) -> tuple[float, float] | None:
    """Resolve an economic [p_lo, p_hi] bracket around reference yield/price.

    When `bond`, `settlement_date`, and `y_ref` are available, converts `[y_ref + w, y_ref - w]`
    using the exact fixed-income pricer. Otherwise uses a symmetric relative price window around
    `p_ref` (clamped inside the observed book prices).
    """
    if len(demand_curve) < 2:
        return None
    xs, ys = _sorted_curve_arrays(demand_curve)
    p_min, p_max = float(xs[0]), float(xs[-1])
    if p_max - p_min <= 1e-12:
        return None

    if bond is not None and settlement_date is not None and y_ref is not None:
        w = window_bps * 1e-4
        y_low = max(1e-6, y_ref - w)
        y_high = y_ref + w
        p_hi = price_bond(bond, settlement_date, ytm=y_low).clean_price
        p_lo = price_bond(bond, settlement_date, ytm=y_high).clean_price
        if p_hi > p_lo + 1e-12 and p_hi > p_min + 1e-12 and p_lo < p_max - 1e-12:
            return (float(p_lo), float(p_hi))

    p_center = p_ref if p_ref is not None else 0.5 * (p_min + p_max)
    p_center = min(max(p_center, p_min), p_max)
    pct_half = price_window_pct if price_window_pct is not None else (window_bps * 1e-4) * 7.0
    p_lo = max(p_min, p_center * (1.0 - pct_half))
    p_hi = min(p_max, p_center * (1.0 + pct_half))

    q_lo = _eval_demand_at_price(xs, ys, p_lo)
    q_hi = _eval_demand_at_price(xs, ys, p_hi)
    if p_hi - p_lo <= 1e-12 or abs(q_lo - q_hi) <= 1e-12:
        return (p_min, p_max)
    return (float(p_lo), float(p_hi))


def midpoint_arc_elasticity(
    demand_curve: Sequence[DemandPoint],
    *,
    p_ref: float | None = None,
    y_ref: float | None = None,
    bond: TermSheet | None = None,
    settlement_date: date | None = None,
    window_bps: float = 10.0,
    price_window_pct: float | None = None,
) -> float | None:
    """Compute midpoint arc price elasticity of demand E_d = ((dQ/Q_mid) / (dP/P_mid)).

    Evaluated across an explicit yield window (±window_bps mapped with the real pricer) or
    symmetric price window rather than bid count indices, making it invariant to splitting bids.
    """
    if len(demand_curve) < 2:
        return None
    xs, ys = _sorted_curve_arrays(demand_curve)
    window = compute_price_window(
        demand_curve,
        p_ref=p_ref,
        y_ref=y_ref,
        bond=bond,
        settlement_date=settlement_date,
        window_bps=window_bps,
        price_window_pct=price_window_pct,
    )
    if window is None:
        return None

    p1, p2 = window
    q1 = _eval_demand_at_price(xs, ys, p1)
    q2 = _eval_demand_at_price(xs, ys, p2)

    if abs(p2 - p1) <= 1e-12 or (q1 + q2) <= 0.0:
        p1, q1 = float(xs[0]), float(ys[0])
        p2, q2 = float(xs[-1]), float(ys[-1])

    if abs(p2 - p1) <= 1e-12 or (q1 + q2) <= 0.0:
        return None
    if abs(q2 - q1) <= 1e-12:
        return 0.0

    pct_q = (q2 - q1) / (0.5 * (q1 + q2))
    pct_p = (p2 - p1) / (0.5 * (p1 + p2))
    return min(0.0, float(pct_q / pct_p))


def demand_sensitivity_per_bp(
    demand_curve: Sequence[DemandPoint],
    *,
    y_ref: float,
    bond: TermSheet,
    settlement_date: date,
    window_bps: float = 10.0,
) -> float | None:
    """Compute desk sensitivity dQ/dy (demand gained per basis point of yield concession)."""
    if len(demand_curve) < 2 or window_bps <= 0.0:
        return None
    xs, ys = _sorted_curve_arrays(demand_curve)
    w = window_bps * 1e-4
    y_low = max(1e-6, y_ref - w)
    y_high = y_ref + w
    p_hi = price_bond(bond, settlement_date, ytm=y_low).clean_price
    p_lo = price_bond(bond, settlement_date, ytm=y_high).clean_price
    q_lo = _eval_demand_at_price(xs, ys, p_lo)
    q_hi = _eval_demand_at_price(xs, ys, p_hi)
    return max(0.0, float((q_lo - q_hi) / (2.0 * window_bps)))


def point_elasticity(
    demand_curve: Sequence[DemandPoint],
    *,
    target_price: float | None = None,
    bandwidth_fraction: float = 0.12,
) -> float | None:
    """Compute local point price elasticity E_d = (dQ/dP) * (P/Q) via monotone PCHIP.

    For dense curves (n >= 8), smooths Q(P) with a Gaussian-weighted local-linear smoother
    on a 41-point uniform price grid (preserving affine Q = a - bP without bias), projects
    to monotonicity with antitonic PAVA, and differentiates via Fritsch-Carlson PCHIP at
    `target_price`. For shorter curves, differentiates PCHIP directly on the curve knots.
    """
    active = [pt for pt in demand_curve if pt.cumulative_quantity > 0.0 and pt.price > 0.0]
    if len(active) < 2:
        return None

    xs, ys = _sorted_curve_arrays(active)
    span = float(xs[-1] - xs[0])
    if span <= 1e-12:
        return None

    p_target = (
        min(max(target_price, float(xs[0])), float(xs[-1]))
        if target_price is not None and target_price > 0.0
        else float(0.5 * (xs[0] + xs[-1]))
    )

    if len(xs) < 8:
        grid = xs
        qy_mono = _antitonic_pava(ys)
    else:
        bw = max(1e-6, bandwidth_fraction * span)
        grid = np.linspace(float(xs[0]), float(xs[-1]), 41, dtype=np.float64)
        qy = np.empty_like(grid)
        for j, x0 in enumerate(grid):
            w = np.exp(-0.5 * ((xs - float(x0)) / bw) ** 2)
            dx = xs - float(x0)
            sw = float(np.sum(w))
            sx = float(np.sum(w * dx))
            sy = float(np.sum(w * ys))
            sxx = float(np.sum(w * dx * dx))
            sxy = float(np.sum(w * dx * ys))
            det = sw * sxx - sx * sx
            if det > 1e-14 and sw > 0.0:
                qy[j] = (sxx * sy - sx * sxy) / det
            elif sw > 0.0:
                qy[j] = sy / sw
            else:
                qy[j] = _eval_demand_at_price(xs, ys, float(x0))
        qy_mono = _antitonic_pava(np.clip(qy, 0.0, None))

    slopes = _pchip_slopes(grid, qy_mono)
    q_val, slope = _eval_pchip(grid, qy_mono, slopes, p_target)
    if q_val <= 1e-12:
        return None
    return min(0.0, float(slope * (p_target / q_val)))
