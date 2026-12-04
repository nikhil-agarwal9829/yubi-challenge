"""Numba @_njit_cache compiled fixed-income kernels for pricing, YTM, and risk.

Uses strict IEEE-754 floating-point semantics (fastmath=False) so batch results match the
scalar reference engine within < 1e-12 on both price/accrued and YTM.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any, TypeVar, cast

import numpy as np
from numpy.typing import NDArray

_F = TypeVar("_F", bound=Callable[..., Any])

try:
    from numba import njit as _numba_njit

    NUMBA_AVAILABLE = True
except ImportError:  # pragma: no cover - defensive fallback
    NUMBA_AVAILABLE = False
    _numba_njit = None  # type: ignore[assignment]


def _njit_cache(fn: _F) -> _F:
    if _numba_njit is not None:
        return cast(_F, _numba_njit(cache=True)(fn))
    return fn


@_njit_cache
def _nb_dirty_row(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    row: int,
    length: int,
    ytm: float,
    eff_freq: float,
) -> float:
    base = 1.0 + ytm / eff_freq
    total = 0.0
    for k in range(length):
        total += amounts[row, k] * (base ** (-eff_freq * times[row, k]))
    return total


@_njit_cache
def _nb_dirty_safe_row(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    row: int,
    length: int,
    ytm: float,
    eff_freq: float,
) -> tuple[bool, float]:
    base = 1.0 + ytm / eff_freq
    if base <= 0.0:
        return False, 0.0
    log_base = math.log(base)
    total = 0.0
    for k in range(length):
        t = times[row, k]
        exponent = -eff_freq * t * log_base
        if exponent > 700.0:
            return False, 0.0
        total += amounts[row, k] * math.exp(exponent)
    if not math.isfinite(total):
        return False, 0.0
    return True, total


@_njit_cache
def _nb_dirty_and_deriv_row(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    row: int,
    length: int,
    ytm: float,
    eff_freq: float,
) -> tuple[float, float]:
    base = 1.0 + ytm / eff_freq
    dirty = 0.0
    deriv = 0.0
    for k in range(length):
        t = times[row, k]
        amt = amounts[row, k]
        exp_val = -eff_freq * t
        dirty += amt * (base**exp_val)
        deriv += amt * (-t) * (base ** (exp_val - 1.0))
    return dirty, deriv


@_njit_cache
def _nb_brent_row(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    row: int,
    length: int,
    target_dirty: float,
    eff_freq: float,
    a: float,
    b: float,
    tol: float,
    max_iter: int,
) -> tuple[bool, float, int]:
    fa = _nb_dirty_row(times, amounts, row, length, a, eff_freq) - target_dirty
    fb = _nb_dirty_row(times, amounts, row, length, b, eff_freq) - target_dirty
    if abs(fa) <= tol:
        return True, a, 0
    if abs(fb) <= tol:
        return True, b, 0
    if fa * fb > 0.0:
        return False, 0.0, 0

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
            return True, b, it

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
        fb = _nb_dirty_row(times, amounts, row, length, b, eff_freq) - target_dirty
        if (fb > 0.0 and fc > 0.0) or (fb < 0.0 and fc < 0.0):
            c = a
            fc = fa
            d = b - a
            e = d

    return False, b, max_iter


@_njit_cache
def _nb_ytm_row(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    row: int,
    length: int,
    target_dirty: float,
    eff_freq: float,
    tol: float,
    max_newton_iter: int,
) -> tuple[bool, float, int, int]:
    if length <= 0 or target_dirty <= 0.0 or not math.isfinite(target_dirty):
        return False, 0.0, 0, 0

    amt_sum = 0.0
    max_t = 0.0
    for k in range(length):
        amt_sum += amounts[row, k]
        if times[row, k] > max_t:
            max_t = times[row, k]
    if amt_sum <= 0.0:
        return False, 0.0, 0, 0

    max_ft = max(1.0, eff_freq * max_t)
    min_safe_base = math.exp(-650.0 / max_ft)
    lo_hard = max(-0.99 * eff_freq, eff_freq * (min_safe_base - 1.0))

    lo = 0.0
    ok_lo, p_lo = _nb_dirty_safe_row(times, amounts, row, length, lo, eff_freq)
    while ok_lo and p_lo < target_dirty and lo > lo_hard:
        cand_lo = max(lo_hard, lo - 0.1 if lo > -0.5 else 0.5 * (lo + lo_hard))
        ok_cand, p_cand = _nb_dirty_safe_row(times, amounts, row, length, cand_lo, eff_freq)
        if not ok_cand:
            break
        lo = cand_lo
        p_lo = p_cand
        if p_lo >= target_dirty or cand_lo == lo_hard:
            break

    hi = 0.25
    ok_hi, p_hi = _nb_dirty_safe_row(times, amounts, row, length, hi, eff_freq)
    while ((not ok_hi) or p_hi > target_dirty) and hi < 1000.0:
        hi *= 2.0
        ok_hi, p_hi = _nb_dirty_safe_row(times, amounts, row, length, hi, eff_freq)

    if (not ok_lo) or (not ok_hi) or p_lo < target_dirty or p_hi > target_dirty:
        return False, 0.0, 0, 0

    y = max(lo + 1e-8, min(hi - 1e-8, 0.06))
    for it in range(1, max_newton_iter + 1):
        base = 1.0 + y / eff_freq
        if base <= 0.0:
            y = 0.5 * (lo + hi)
            continue
        dirty, deriv = _nb_dirty_and_deriv_row(times, amounts, row, length, y, eff_freq)
        if not (math.isfinite(dirty) and math.isfinite(deriv)):
            y = 0.5 * (lo + hi)
            continue
        err = dirty - target_dirty
        if abs(err) <= tol:
            return True, y, it, 0
        if err > 0.0:
            lo = y
        else:
            hi = y
        if deriv == 0.0:
            y = 0.5 * (lo + hi)
            continue
        y_next = y - err / deriv
        y = (
            0.5 * (lo + hi)
            if (not math.isfinite(y_next)) or y_next <= lo or y_next >= hi
            else y_next
        )

    ok_b, y_b, b_iters = _nb_brent_row(
        times, amounts, row, length, target_dirty, eff_freq, lo, hi, tol, 100
    )
    return ok_b, y_b, b_iters, 1


@_njit_cache
def numba_price_batch(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    lengths: NDArray[np.int32],
    eff_freqs: NDArray[np.float64],
    accrued: NDArray[np.float64],
    yields: NDArray[np.float64],
    out_clean: NDArray[np.float64],
    out_dirty: NDArray[np.float64],
) -> None:
    """Compute clean and dirty prices for a struct-of-arrays bond batch."""
    n = lengths.shape[0]
    for i in range(n):
        length = int(lengths[i])
        if length <= 0:
            out_dirty[i] = 0.0
            out_clean[i] = -accrued[i]
            continue
        dirty = _nb_dirty_row(times, amounts, i, length, float(yields[i]), float(eff_freqs[i]))
        out_dirty[i] = dirty
        out_clean[i] = dirty - accrued[i]


@_njit_cache
def numba_ytm_batch(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    lengths: NDArray[np.int32],
    eff_freqs: NDArray[np.float64],
    target_dirty: NDArray[np.float64],
    tol: float,
    max_newton_iter: int,
    out_ytm: NDArray[np.float64],
    out_iters: NDArray[np.int32],
    out_brent: NDArray[np.int8],
    out_ok: NDArray[np.int8],
) -> None:
    """Solve YTM for every bond row via safeguarded Newton + Brent fallback."""
    n = lengths.shape[0]
    for i in range(n):
        ok, y, iters, used_brent = _nb_ytm_row(
            times,
            amounts,
            i,
            int(lengths[i]),
            float(target_dirty[i]),
            float(eff_freqs[i]),
            tol,
            max_newton_iter,
        )
        out_ok[i] = 1 if ok else 0
        out_ytm[i] = y
        out_iters[i] = iters
        out_brent[i] = used_brent


@_njit_cache
def numba_risk_batch(
    times: NDArray[np.float64],
    amounts: NDArray[np.float64],
    lengths: NDArray[np.int32],
    eff_freqs: NDArray[np.float64],
    accrued: NDArray[np.float64],
    yields: NDArray[np.float64],
    out_clean: NDArray[np.float64],
    out_dirty: NDArray[np.float64],
    out_mac: NDArray[np.float64],
    out_mod: NDArray[np.float64],
    out_conv: NDArray[np.float64],
    out_dv01: NDArray[np.float64],
    out_elas: NDArray[np.float64],
) -> None:
    """Compute price + full analytic risk metrics for every bond row."""
    n = lengths.shape[0]
    for i in range(n):
        length = int(lengths[i])
        f = float(eff_freqs[i])
        y = float(yields[i])
        base = 1.0 + y / f
        inv_f = 1.0 / f
        dirty = 0.0
        w_t = 0.0
        conv_sum = 0.0
        for k in range(length):
            t = times[i, k]
            pv = amounts[i, k] * (base ** (-f * t))
            dirty += pv
            w_t += t * pv
            conv_sum += t * (t + inv_f) * pv

        out_dirty[i] = dirty
        out_clean[i] = dirty - accrued[i]
        if dirty <= 0.0:
            out_mac[i] = 0.0
            out_mod[i] = 0.0
            out_conv[i] = 0.0
            out_dv01[i] = 0.0
            out_elas[i] = 0.0
        else:
            mac = w_t / dirty
            mod = mac / base
            out_mac[i] = mac
            out_mod[i] = mod
            out_conv[i] = (conv_sum / dirty) / (base * base)
            out_dv01[i] = mod * dirty * 0.0001
            out_elas[i] = -mod * y


def warmup_numba() -> None:
    """Compile and populate the on-disk Numba cache for all kernels."""
    if not NUMBA_AVAILABLE:
        return
    t = np.array([[0.5, 1.0]], dtype=np.float64)
    a = np.array([[3.5, 103.5]], dtype=np.float64)
    lengths = np.array([2], dtype=np.int32)
    freqs = np.array([2.0], dtype=np.float64)
    acc = np.array([0.0], dtype=np.float64)
    y = np.array([0.07], dtype=np.float64)
    out_c = np.zeros(1, dtype=np.float64)
    out_d = np.zeros(1, dtype=np.float64)
    out_m = np.zeros(1, dtype=np.float64)
    out_md = np.zeros(1, dtype=np.float64)
    out_cv = np.zeros(1, dtype=np.float64)
    out_dv = np.zeros(1, dtype=np.float64)
    out_el = np.zeros(1, dtype=np.float64)
    out_y = np.zeros(1, dtype=np.float64)
    out_it = np.zeros(1, dtype=np.int32)
    out_br = np.zeros(1, dtype=np.int8)
    out_ok = np.zeros(1, dtype=np.int8)

    numba_price_batch(t, a, lengths, freqs, acc, y, out_c, out_d)
    numba_risk_batch(
        t, a, lengths, freqs, acc, y, out_c, out_d, out_m, out_md, out_cv, out_dv, out_el
    )
    numba_ytm_batch(
        t, a, lengths, freqs, np.array([100.0]), 1e-12, 50, out_y, out_it, out_br, out_ok
    )
    # Trigger internal Brent branch as well (max_newton_iter=0)
    numba_ytm_batch(
        t, a, lengths, freqs, np.array([100.0]), 1e-12, 0, out_y, out_it, out_br, out_ok
    )
