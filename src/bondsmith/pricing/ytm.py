"""Yield-to-maturity solver (safeguarded analytic Newton-Raphson + Brent fallback)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ConvergenceError, ValidationError
from bondsmith.domain.models import TermSheet
from bondsmith.pricing.scalar import (
    dirty_price_from_times,
    extract_remaining_cashflows_and_times,
)
from bondsmith.pricing.tbill import tbill_yield_from_price


@dataclass(frozen=True)
class YTMResult:
    """Solved yield-to-maturity with convergence diagnostics."""

    ytm: float
    iterations: int
    method: str
    dirty_price: float
    clean_price: float


def _dirty_and_deriv(
    times: list[float],
    amounts: list[float],
    y: float,
    eff_freq: float,
) -> tuple[float, float]:
    base = 1.0 + y / eff_freq
    if base <= 0.0:
        raise ValueError("1 + y/f <= 0")
    inv_base = 1.0 / base
    log_base = math.log(base)
    dirty = 0.0
    d_dirty = 0.0
    for t, amt in zip(times, amounts, strict=True):
        exponent = -eff_freq * t * log_base
        if exponent > 700.0:
            raise OverflowError("Discount factor exceeds float64 range")
        df = math.exp(exponent)
        pv = amt * df
        dirty += pv
        d_dirty += -t * pv * inv_base
    return dirty, d_dirty


def _safe_dirty(
    times: list[float],
    amounts: list[float],
    y: float,
    eff_freq: float,
) -> float | None:
    base = 1.0 + y / eff_freq
    if base <= 0.0:
        return None
    log_base = math.log(base)
    total = 0.0
    for t, amt in zip(times, amounts, strict=True):
        exponent = -eff_freq * t * log_base
        if exponent > 700.0:
            return None
        total += amt * math.exp(exponent)
    return total if math.isfinite(total) else None


def _brent_solve(
    times: list[float],
    amounts: list[float],
    target_dirty: float,
    eff_freq: float,
    a: float,
    b: float,
    *,
    tol: float = 1e-12,
    max_iter: int = 100,
) -> tuple[float, int]:
    """Brent's root-finding method (zeroin) on f(y) = Dirty(y) - target_dirty."""
    fa = dirty_price_from_times(times, amounts, a, int(eff_freq)) - target_dirty
    fb = dirty_price_from_times(times, amounts, b, int(eff_freq)) - target_dirty

    if abs(fa) <= tol:
        return a, 0
    if abs(fb) <= tol:
        return b, 0
    if fa * fb > 0.0:
        raise ConvergenceError(
            "Target price outside YTM bracket",
            diagnostics={"a": a, "b": b, "fa": fa, "fb": fb, "target_dirty": target_dirty},
        )

    c = a
    fc = fa
    d = b - a
    e = d
    eps = 2.220446049250313e-16

    for it in range(1, max_iter + 1):
        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb

        tol1 = 2.0 * eps * abs(b) + 0.5 * 1e-13
        xm = 0.5 * (c - b)
        if abs(fb) <= tol or abs(xm) <= tol1:
            return b, it

        if abs(e) >= tol1 and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:
                p = 2.0 * xm * s
                q = 1.0 - s
            else:
                q_r = fa / fc
                r_r = fb / fc
                p = s * (2.0 * xm * q_r * (q_r - r_r) - (b - a) * (r_r - 1.0))
                q = (q_r - 1.0) * (r_r - 1.0) * (s - 1.0)
            if p > 0.0:
                q = -q
            p = abs(p)
            min1 = 3.0 * xm * q - abs(tol1 * q)
            min2 = abs(e * q)
            if 2.0 * p < (min1 if min1 < min2 else min2):
                e = d
                d = p / q
            else:
                d = xm
                e = d
        else:
            d = xm
            e = d

        a = b
        fa = fb
        b += d if abs(d) > tol1 else (tol1 if xm > 0.0 else -tol1)
        fb = dirty_price_from_times(times, amounts, b, int(eff_freq)) - target_dirty
        if (fb > 0.0 and fc > 0.0) or (fb < 0.0 and fc < 0.0):
            c = a
            fc = fa
            d = b - a
            e = d

    raise ConvergenceError(
        "Brent solver exceeded max iterations",
        diagnostics={"last_y": b, "price_err": fb, "target_dirty": target_dirty},
    )


def solve_ytm_from_times(
    times: list[float],
    amounts: list[float],
    target_dirty: float,
    frequency: int,
    *,
    bond_id: str = "",
    tol: float = 1e-12,
    max_newton_iter: int = 50,
    initial_guess: float = 0.06,
) -> YTMResult:
    """Solve Dirty(y) == target_dirty using safeguarded Newton-Raphson + Brent fallback."""
    if not times or target_dirty <= 0.0 or not math.isfinite(target_dirty):
        raise ConvergenceError(
            f"Invalid YTM target dirty price {target_dirty} for bond {bond_id}",
            diagnostics={"bond_id": bond_id, "target_dirty": target_dirty},
        )
    if sum(amounts) <= 0.0:
        raise ConvergenceError(
            f"Non-positive remaining cash flows for bond {bond_id}",
            diagnostics={"bond_id": bond_id},
        )

    eff_freq = float(frequency if frequency > 0 else 1)
    max_ft = max(1.0, eff_freq * max(times))
    min_safe_base = math.exp(-650.0 / max_ft)
    lo_hard = max(-0.99 * eff_freq, eff_freq * (min_safe_base - 1.0))

    # Build overflow-safe bracket [lo, hi] where Dirty(lo) >= target >= Dirty(hi)
    lo = 0.0
    p_lo = _safe_dirty(times, amounts, lo, eff_freq)
    while p_lo is not None and p_lo < target_dirty and lo > lo_hard:
        cand_lo = max(lo_hard, lo - 0.1 if lo > -0.5 else 0.5 * (lo + lo_hard))
        p_cand = _safe_dirty(times, amounts, cand_lo, eff_freq)
        if p_cand is None:
            break
        lo = cand_lo
        p_lo = p_cand
        if p_lo >= target_dirty or cand_lo == lo_hard:
            break

    hi = 0.25
    p_hi = _safe_dirty(times, amounts, hi, eff_freq)
    while (p_hi is None or p_hi > target_dirty) and hi < 1000.0:
        hi *= 2.0
        p_hi = _safe_dirty(times, amounts, hi, eff_freq)

    if p_lo is None or p_hi is None or p_lo < target_dirty or p_hi > target_dirty:
        raise ConvergenceError(
            f"Target price {target_dirty} outside overflow-safe bracket [{lo}, {hi}]",
            diagnostics={"bond_id": bond_id, "lo": lo, "hi": hi, "target_dirty": target_dirty},
        )

    y = max(lo + 1e-8, min(hi - 1e-8, initial_guess))
    for it in range(1, max_newton_iter + 1):
        try:
            dirty, deriv = _dirty_and_deriv(times, amounts, y, eff_freq)
        except (ValueError, OverflowError):
            y = 0.5 * (lo + hi)
            continue

        err = dirty - target_dirty
        if abs(err) <= tol:
            return YTMResult(
                ytm=y,
                iterations=it,
                method="newton",
                dirty_price=dirty,
                clean_price=dirty,
            )

        if err > 0.0:
            lo = y
        else:
            hi = y

        if deriv == 0.0 or not math.isfinite(deriv):
            y = 0.5 * (lo + hi)
            continue

        y_next = y - err / deriv
        # Safeguard: stay strictly inside current bracket [lo, hi]
        y = 0.5 * (lo + hi) if not math.isfinite(y_next) or y_next <= lo or y_next >= hi else y_next

    y_brent, b_iters = _brent_solve(
        times, amounts, target_dirty, eff_freq, lo, hi, tol=tol, max_iter=100
    )
    dirty_b = dirty_price_from_times(times, amounts, y_brent, int(eff_freq))
    return YTMResult(
        ytm=y_brent,
        iterations=b_iters,
        method="brent",
        dirty_price=dirty_b,
        clean_price=dirty_b,
    )


def solve_ytm(
    bond: TermSheet,
    settlement_date: date,
    *,
    clean_price: float | None = None,
    dirty_price: float | None = None,
    tol: float = 1e-12,
) -> YTMResult:
    """Solve bond Yield-to-Maturity from clean_price or dirty_price."""
    if clean_price is None and dirty_price is None:
        raise ValidationError("solve_ytm requires either clean_price or dirty_price")

    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        mkt_p = clean_price if clean_price is not None else dirty_price
        assert mkt_p is not None
        days = (bond.maturity_date - settlement_date).days
        basis = 360 if "360" in bond.day_count else 365
        fv = float(bond.redemption_value if bond.redemption_value is not None else bond.face_value)
        true_y, _ = tbill_yield_from_price(fv, mkt_p, days, basis=basis)
        return YTMResult(
            ytm=true_y,
            iterations=1,
            method="closed_form",
            dirty_price=mkt_p,
            clean_price=mkt_p,
        )

    times, amounts, accrued = extract_remaining_cashflows_and_times(bond, settlement_date)
    if dirty_price is not None:
        target_dirty = dirty_price
        resolved_clean = dirty_price - accrued
    else:
        assert clean_price is not None
        target_dirty = clean_price + accrued
        resolved_clean = clean_price

    res = solve_ytm_from_times(
        times, amounts, target_dirty, bond.frequency, bond_id=bond.bond_id, tol=tol
    )
    return YTMResult(
        ytm=res.ytm,
        iterations=res.iterations,
        method=res.method,
        dirty_price=res.dirty_price,
        clean_price=resolved_clean,
    )
