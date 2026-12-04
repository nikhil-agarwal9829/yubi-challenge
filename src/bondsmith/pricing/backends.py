"""Pluggable pricing execution backends: scalar, numpy (SoA vectorised), and numba (@njit)."""

from __future__ import annotations

import math
import os
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
from numpy.typing import NDArray

from bondsmith.conventions.registry import Registry
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ConvergenceError, ValidationError
from bondsmith.domain.models import PricingResult, TermSheet
from bondsmith.pricing.numba_kernels import (
    NUMBA_AVAILABLE,
    numba_price_batch,
    numba_risk_batch,
    numba_ytm_batch,
)
from bondsmith.pricing.risk import compute_risk_from_times
from bondsmith.pricing.scalar import dirty_price_from_times
from bondsmith.pricing.schedule_cache import get_cached_cashflow_times
from bondsmith.pricing.tbill import price_tbill
from bondsmith.pricing.ytm import _brent_solve, _safe_dirty, solve_ytm_from_times


@dataclass(frozen=True)
class CashFlowBatch:
    """Struct-of-Arrays (SoA) batch of cash-flow times and amounts padded to max length."""

    bonds: tuple[TermSheet, ...]
    settlement_dates: tuple[date, ...]
    times: NDArray[np.float64]  # shape (N, M)
    amounts: NDArray[np.float64]  # shape (N, M)
    mask: NDArray[np.float64]  # shape (N, M): 1.0 active, 0.0 padding
    lengths: NDArray[np.int32]  # shape (N,)
    eff_freqs: NDArray[np.float64]  # shape (N,)
    accrued: NDArray[np.float64]  # shape (N,)
    raw_rows: tuple[tuple[list[float], list[float], float], ...]
    tbill_indices: tuple[int, ...]


@dataclass(frozen=True)
class BatchPricingResult:
    """Vectorized valuation, yield, risk, and solver telemetry for a batch of bonds."""

    clean_prices: NDArray[np.float64]
    dirty_prices: NDArray[np.float64]
    accrued_interests: NDArray[np.float64]
    ytms: NDArray[np.float64]
    macaulay_durations: NDArray[np.float64]
    modified_durations: NDArray[np.float64]
    convexities: NDArray[np.float64]
    dv01s: NDArray[np.float64]
    yield_elasticities: NDArray[np.float64]
    ytm_iterations: NDArray[np.int32]
    brent_fallbacks: NDArray[np.int8]
    backend_used: str


def prepare_cashflow_batch(
    bonds: Sequence[TermSheet],
    settlement_dates: Sequence[date] | date,
    *,
    use_cache: bool = True,
) -> CashFlowBatch:
    """Build SoA padded arrays (N, M) + active mask once per bond batch."""
    n = len(bonds)
    if isinstance(settlement_dates, date):
        settle_tuple = (settlement_dates,) * n
    else:
        if len(settlement_dates) != n:
            raise ValidationError(
                f"settlement_dates length ({len(settlement_dates)}) != bonds length ({n})"
            )
        settle_tuple = tuple(settlement_dates)

    raw_rows: list[tuple[list[float], list[float], float]] = []
    tbill_indices: list[int] = []
    lengths = np.zeros(n, dtype=np.int32)
    eff_freqs = np.ones(n, dtype=np.float64)
    accrued = np.zeros(n, dtype=np.float64)
    max_len = 1

    for idx, (bond, settle) in enumerate(zip(bonds, settle_tuple, strict=True)):
        if bond.coupon_type == CouponType.TBILL_DISCOUNT:
            tbill_indices.append(idx)
            raw_rows.append(([], [], 0.0))
            eff_freqs[idx] = 1.0
            continue
        t_list, a_list, acc = get_cached_cashflow_times(bond, settle, use_cache=use_cache)
        if not t_list:
            raise ValidationError(f"Bond {bond.bond_id} has no remaining cash flows after {settle}")
        raw_rows.append((t_list, a_list, acc))
        m_i = len(t_list)
        lengths[idx] = m_i
        eff_freqs[idx] = float(bond.frequency if bond.frequency > 0 else 1)
        accrued[idx] = acc
        if m_i > max_len:
            max_len = m_i

    times_arr = np.zeros((n, max_len), dtype=np.float64)
    amounts_arr = np.zeros((n, max_len), dtype=np.float64)
    mask_arr = np.zeros((n, max_len), dtype=np.float64)

    for idx, (t_list, a_list, _) in enumerate(raw_rows):
        m_i = len(t_list)
        if m_i > 0:
            times_arr[idx, :m_i] = t_list
            amounts_arr[idx, :m_i] = a_list
            mask_arr[idx, :m_i] = 1.0

    return CashFlowBatch(
        bonds=tuple(bonds),
        settlement_dates=settle_tuple,
        times=times_arr,
        amounts=amounts_arr,
        mask=mask_arr,
        lengths=lengths,
        eff_freqs=eff_freqs,
        accrued=accrued,
        raw_rows=tuple(raw_rows),
        tbill_indices=tuple(tbill_indices),
    )


def _validate_batch_quotes(
    n: int,
    ytms: Sequence[float] | NDArray[np.float64] | None,
    clean_prices: Sequence[float] | NDArray[np.float64] | None,
    dirty_prices: Sequence[float] | NDArray[np.float64] | None,
) -> tuple[str, NDArray[np.float64]]:
    supplied = [
        name
        for name, val in (
            ("yield", ytms),
            ("clean_price", clean_prices),
            ("dirty_price", dirty_prices),
        )
        if val is not None
    ]
    if len(supplied) != 1:
        raise ValidationError(
            "price_batch requires exactly one of ytms, clean_prices, or dirty_prices"
        )
    mode = supplied[0]
    raw = ytms if ytms is not None else (clean_prices if clean_prices is not None else dirty_prices)
    arr = np.asarray(raw, dtype=np.float64)
    if arr.shape != (n,):
        raise ValidationError(f"Expected quote array of shape ({n},), got {arr.shape}")
    return mode, arr


class PricingBackend(ABC):
    """Strategy interface for bond pricing execution backends."""

    name: str

    @abstractmethod
    def price_single(
        self,
        bond: TermSheet,
        settlement_date: date,
        *,
        ytm: float | None = None,
        clean_price: float | None = None,
        dirty_price: float | None = None,
        use_cache: bool = True,
    ) -> PricingResult:
        """Price a single bond using this execution backend."""

    @abstractmethod
    def price_batch(
        self,
        bonds: Sequence[TermSheet],
        settlement_dates: Sequence[date] | date,
        *,
        ytms: Sequence[float] | NDArray[np.float64] | None = None,
        clean_prices: Sequence[float] | NDArray[np.float64] | None = None,
        dirty_prices: Sequence[float] | NDArray[np.float64] | None = None,
        precomputed: CashFlowBatch | None = None,
        compute_risk: bool = True,
        use_cache: bool = True,
    ) -> BatchPricingResult:
        """Price a batch of bonds and optionally compute analytic risk sensitivities."""


def _batch_to_single_result(
    bond: TermSheet,
    settlement_date: date,
    batch_res: BatchPricingResult,
    quote_source: str,
) -> PricingResult:
    return PricingResult(
        bond_id=bond.bond_id,
        settlement_date=settlement_date,
        clean_price=float(batch_res.clean_prices[0]),
        dirty_price=float(batch_res.dirty_prices[0]),
        accrued_interest=float(batch_res.accrued_interests[0]),
        ytm=float(batch_res.ytms[0]),
        macaulay_duration=float(batch_res.macaulay_durations[0]),
        modified_duration=float(batch_res.modified_durations[0]),
        convexity=float(batch_res.convexities[0]),
        dv01=float(batch_res.dv01s[0]),
        yield_elasticity=float(batch_res.yield_elasticities[0]),
        quote_source=quote_source,
        backend_used=batch_res.backend_used,
        passthrough=dict(bond.passthrough),
    )


def _overlay_tbills(
    batch: CashFlowBatch,
    mode: str,
    vals: NDArray[np.float64],
    clean_out: NDArray[np.float64],
    dirty_out: NDArray[np.float64],
    acc_out: NDArray[np.float64],
    ytms_out: NDArray[np.float64],
    mac_out: NDArray[np.float64],
    mod_out: NDArray[np.float64],
    conv_out: NDArray[np.float64],
    dv01_out: NDArray[np.float64],
    elas_out: NDArray[np.float64],
    iters_out: NDArray[np.int32],
) -> None:
    for idx in batch.tbill_indices:
        bond = batch.bonds[idx]
        settle = batch.settlement_dates[idx]
        v = float(vals[idx])
        res = (
            price_tbill(bond, settle, ytm=v)
            if mode == "yield"
            else price_tbill(bond, settle, price=v)
        )
        clean_out[idx] = res.clean_price
        dirty_out[idx] = res.dirty_price
        acc_out[idx] = res.accrued_interest
        ytms_out[idx] = res.ytm
        mac_out[idx] = res.macaulay_duration
        mod_out[idx] = res.modified_duration
        conv_out[idx] = res.convexity
        dv01_out[idx] = res.dv01
        elas_out[idx] = res.yield_elasticity
        iters_out[idx] = 1


class ScalarBackend(PricingBackend):
    """Pure-Python reference pricing backend."""

    name = "scalar"

    def price_single(
        self,
        bond: TermSheet,
        settlement_date: date,
        *,
        ytm: float | None = None,
        clean_price: float | None = None,
        dirty_price: float | None = None,
        use_cache: bool = True,
    ) -> PricingResult:
        if bond.coupon_type == CouponType.TBILL_DISCOUNT:
            mkt_p = clean_price if clean_price is not None else dirty_price
            return price_tbill(bond, settlement_date, ytm=ytm, price=mkt_p)

        times, amounts, accrued = get_cached_cashflow_times(
            bond, settlement_date, use_cache=use_cache
        )
        if not times:
            raise ValidationError(
                f"Bond {bond.bond_id} has no remaining cash flows after {settlement_date}"
            )

        if ytm is not None:
            resolved_y = float(ytm)
            dirty = dirty_price_from_times(times, amounts, resolved_y, bond.frequency)
            clean = dirty - accrued
            quote_source = "yield"
        elif clean_price is not None:
            target_dirty = float(clean_price) + accrued
            y_res = solve_ytm_from_times(
                times, amounts, target_dirty, bond.frequency, bond_id=bond.bond_id
            )
            resolved_y = y_res.ytm
            dirty = target_dirty
            clean = float(clean_price)
            quote_source = "clean_price"
        elif dirty_price is not None:
            target_dirty = float(dirty_price)
            y_res = solve_ytm_from_times(
                times, amounts, target_dirty, bond.frequency, bond_id=bond.bond_id
            )
            resolved_y = y_res.ytm
            dirty = target_dirty
            clean = dirty - accrued
            quote_source = "dirty_price"
        else:
            raise ValidationError("price_bond requires one of ytm, clean_price, or dirty_price")

        risk = compute_risk_from_times(times, amounts, resolved_y, bond.frequency, dirty=dirty)
        return PricingResult(
            bond_id=bond.bond_id,
            settlement_date=settlement_date,
            clean_price=clean,
            dirty_price=dirty,
            accrued_interest=accrued,
            ytm=resolved_y,
            macaulay_duration=risk.macaulay_duration,
            modified_duration=risk.modified_duration,
            convexity=risk.convexity,
            dv01=risk.dv01,
            yield_elasticity=risk.yield_elasticity,
            quote_source=quote_source,
            backend_used=self.name,
            passthrough=dict(bond.passthrough),
        )

    def price_batch(
        self,
        bonds: Sequence[TermSheet],
        settlement_dates: Sequence[date] | date,
        *,
        ytms: Sequence[float] | NDArray[np.float64] | None = None,
        clean_prices: Sequence[float] | NDArray[np.float64] | None = None,
        dirty_prices: Sequence[float] | NDArray[np.float64] | None = None,
        precomputed: CashFlowBatch | None = None,
        compute_risk: bool = True,
        use_cache: bool = True,
    ) -> BatchPricingResult:
        batch = (
            precomputed
            if precomputed is not None
            else prepare_cashflow_batch(bonds, settlement_dates, use_cache=use_cache)
        )
        n = len(batch.bonds)
        mode, vals = _validate_batch_quotes(n, ytms, clean_prices, dirty_prices)

        clean_out = np.zeros(n, dtype=np.float64)
        dirty_out = np.zeros(n, dtype=np.float64)
        acc_out = batch.accrued.copy()
        ytms_out = np.zeros(n, dtype=np.float64)
        mac_out = np.zeros(n, dtype=np.float64)
        mod_out = np.zeros(n, dtype=np.float64)
        conv_out = np.zeros(n, dtype=np.float64)
        dv01_out = np.zeros(n, dtype=np.float64)
        elas_out = np.zeros(n, dtype=np.float64)
        iters_out = np.zeros(n, dtype=np.int32)
        brent_out = np.zeros(n, dtype=np.int8)
        tbill_set = set(batch.tbill_indices)

        for i in range(n):
            if i in tbill_set:
                continue
            t_list, a_list, acc = batch.raw_rows[i]
            bond = batch.bonds[i]
            v = float(vals[i])
            if mode == "yield":
                y = v
                dirty = dirty_price_from_times(t_list, a_list, y, bond.frequency)
                clean = dirty - acc
            else:
                dirty = v + acc if mode == "clean_price" else v
                clean = v if mode == "clean_price" else v - acc
                y_res = solve_ytm_from_times(
                    t_list, a_list, dirty, bond.frequency, bond_id=bond.bond_id
                )
                y = y_res.ytm
                iters_out[i] = y_res.iterations
                brent_out[i] = 1 if y_res.method == "brent" else 0
            clean_out[i] = clean
            dirty_out[i] = dirty
            ytms_out[i] = y
            if compute_risk:
                risk = compute_risk_from_times(t_list, a_list, y, bond.frequency, dirty=dirty)
                mac_out[i] = risk.macaulay_duration
                mod_out[i] = risk.modified_duration
                conv_out[i] = risk.convexity
                dv01_out[i] = risk.dv01
                elas_out[i] = risk.yield_elasticity

        if tbill_set:
            _overlay_tbills(
                batch,
                mode,
                vals,
                clean_out,
                dirty_out,
                acc_out,
                ytms_out,
                mac_out,
                mod_out,
                conv_out,
                dv01_out,
                elas_out,
                iters_out,
            )

        return BatchPricingResult(
            clean_prices=clean_out,
            dirty_prices=dirty_out,
            accrued_interests=acc_out,
            ytms=ytms_out,
            macaulay_durations=mac_out,
            modified_durations=mod_out,
            convexities=conv_out,
            dv01s=dv01_out,
            yield_elasticities=elas_out,
            ytm_iterations=iters_out,
            brent_fallbacks=brent_out,
            backend_used=self.name,
        )


def _numpy_ytm_solve_batch(
    batch: CashFlowBatch,
    target_dirty: NDArray[np.float64],
    active_mask: NDArray[np.bool_],
    *,
    tol: float = 1e-12,
    max_newton_iter: int = 50,
) -> tuple[NDArray[np.float64], NDArray[np.int32], NDArray[np.int8]]:
    """Vectorized safeguarded Newton-Raphson solver with per-bond Brent fallback."""
    n = len(batch.bonds)
    ytms = np.zeros(n, dtype=np.float64)
    iters = np.zeros(n, dtype=np.int32)
    brent_flags = np.zeros(n, dtype=np.int8)

    active_indices = np.flatnonzero(active_mask)
    if len(active_indices) == 0:
        return ytms, iters, brent_flags

    # Fast validation checks matching scalar solve_ytm_from_times
    sub_targets = target_dirty[active_indices]
    if np.any(~np.isfinite(sub_targets)) or np.any(sub_targets <= 0.0):
        bad_i = int(
            active_indices[np.flatnonzero((~np.isfinite(sub_targets)) | (sub_targets <= 0.0))[0]]
        )
        raise ConvergenceError(
            f"Invalid YTM target dirty price {target_dirty[bad_i]} "
            f"for bond {batch.bonds[bad_i].bond_id}"
        )

    times = batch.times[active_indices]
    amounts = batch.amounts[active_indices]
    mask = batch.mask[active_indices]
    freqs = batch.eff_freqs[active_indices]

    row_sums = np.sum(amounts, axis=1)
    if np.any(row_sums <= 0.0):
        bad_local = int(np.flatnonzero(row_sums <= 0.0)[0])
        bad_i = int(active_indices[bad_local])
        raise ConvergenceError(
            f"Non-positive remaining cash flows for bond {batch.bonds[bad_i].bond_id}"
        )

    max_t = np.max(times * mask, axis=1)
    max_ft = np.maximum(1.0, freqs * max_t)
    lo_hard = np.maximum(-0.99 * freqs, freqs * (np.exp(-650.0 / max_ft) - 1.0))

    # Overflow-safe brackets vectorized over active rows (most bonds lie in [0, 0.25])
    m = len(active_indices)
    lo = np.zeros(m, dtype=np.float64)
    hi = np.full(m, 0.25, dtype=np.float64)

    # Scalar overflow-safe bracket expansion only for extreme yields below 0% or above 25%
    exps_zero = -freqs[:, None] * times
    p_lo = row_sums.copy()
    exps_hi_base = 1.0 + hi / freqs
    p_hi = np.sum(
        np.where(mask > 0.0, amounts * np.power(exps_hi_base[:, None], exps_zero), 0.0), axis=1
    )

    extreme_lo = np.flatnonzero(p_lo < sub_targets)
    for k_loc in extreme_lo:
        orig_i = int(active_indices[k_loc])
        t_row, a_row, _ = batch.raw_rows[orig_i]
        cur_lo = 0.0
        cur_p = float(p_lo[k_loc])
        lh = float(lo_hard[k_loc])
        while cur_p < sub_targets[k_loc] and cur_lo > lh:
            cand = max(lh, cur_lo - 0.1 if cur_lo > -0.5 else 0.5 * (cur_lo + lh))
            p_c = _safe_dirty(t_row, a_row, cand, float(freqs[k_loc]))
            if p_c is None:
                break
            cur_lo = cand
            cur_p = p_c
            if cur_p >= sub_targets[k_loc] or cand == lh:
                break
        lo[k_loc] = cur_lo
        p_lo[k_loc] = cur_p

    extreme_hi = np.flatnonzero(~np.isfinite(p_hi) | (p_hi > sub_targets))
    for k_loc in extreme_hi:
        orig_i = int(active_indices[k_loc])
        t_row, a_row, _ = batch.raw_rows[orig_i]
        cur_hi = float(hi[k_loc])
        cur_p_hi: float | None = float(p_hi[k_loc]) if math.isfinite(p_hi[k_loc]) else None
        while (cur_p_hi is None or cur_p_hi > sub_targets[k_loc]) and cur_hi < 1000.0:
            cur_hi *= 2.0
            cur_p_hi = _safe_dirty(t_row, a_row, cur_hi, float(freqs[k_loc]))
        hi[k_loc] = cur_hi
        p_hi[k_loc] = cur_p_hi if cur_p_hi is not None else float("nan")

    bad_bracket = np.flatnonzero((~np.isfinite(p_hi)) | (p_lo < sub_targets) | (p_hi > sub_targets))
    if len(bad_bracket) > 0:
        orig_i = int(active_indices[int(bad_bracket[0])])
        raise ConvergenceError(
            f"Target price {target_dirty[orig_i]} outside bracket for {batch.bonds[orig_i].bond_id}"
        )

    y = np.clip(0.06, lo + 1e-8, hi - 1e-8)
    converged = np.zeros(m, dtype=np.bool_)
    loc_iters = np.zeros(m, dtype=np.int32)
    loc_brent = np.zeros(m, dtype=np.int8)

    all_idx = np.arange(m, dtype=np.intp)
    for it in range(1, max_newton_iter + 1):
        if not np.any(~converged):
            break
        all_active = bool(np.all(~converged))
        rem = all_idx if all_active else np.flatnonzero(~converged)

        y_r = y if all_active else y[rem]
        f_r = freqs if all_active else freqs[rem]
        base = 1.0 + y_r / f_r

        # Safe fallback for any base <= 0
        invalid_base = base <= 0.0
        if np.any(invalid_base):
            inv_idx = rem[invalid_base]
            y[inv_idx] = 0.5 * (lo[inv_idx] + hi[inv_idx])
            valid_sub = ~invalid_base
            if not np.any(valid_sub):
                continue
            rem = rem[valid_sub]
            all_active = False
            y_r = y[rem]
            f_r = freqs[rem]
            base = base[valid_sub]

        t_r = times if all_active else times[rem]
        a_r = amounts if all_active else amounts[rem]
        m_r = mask if all_active else mask[rem]

        exp_grid = exps_zero if all_active else (-f_r[:, None] * t_r)
        pv = np.where(m_r > 0.0, a_r * np.power(base[:, None], exp_grid), 0.0)
        dirty = np.sum(pv, axis=1)
        deriv = -np.sum(pv * t_r, axis=1) / base
        err = dirty - (sub_targets if all_active else sub_targets[rem])

        done_mask = np.abs(err) <= tol
        if np.any(done_mask):
            done_rem = rem[done_mask]
            converged[done_rem] = True
            loc_iters[done_rem] = it

        still_mask = ~done_mask
        if np.any(still_mask):
            s_rem = rem[still_mask]
            s_err = err[still_mask]
            s_deriv = deriv[still_mask]
            s_y = y_r[still_mask]
            lo[s_rem] = np.where(s_err > 0.0, s_y, lo[s_rem])
            hi[s_rem] = np.where(s_err <= 0.0, s_y, hi[s_rem])
            with np.errstate(divide="ignore", invalid="ignore"):
                y_next = np.where(
                    (s_deriv != 0.0) & np.isfinite(s_deriv), s_y - s_err / s_deriv, np.nan
                )
            out_bracket = (~np.isfinite(y_next)) | (y_next <= lo[s_rem]) | (y_next >= hi[s_rem])
            y[s_rem] = np.where(out_bracket, 0.5 * (lo[s_rem] + hi[s_rem]), y_next)

    for k_loc in np.flatnonzero(~converged):
        orig_i = int(active_indices[k_loc])
        t_row, a_row, _ = batch.raw_rows[orig_i]
        yb, b_it = _brent_solve(
            t_row,
            a_row,
            float(sub_targets[k_loc]),
            float(freqs[k_loc]),
            float(lo[k_loc]),
            float(hi[k_loc]),
            tol=tol,
            max_iter=100,
        )
        y[k_loc] = yb
        loc_iters[k_loc] = b_it
        loc_brent[k_loc] = 1

    ytms[active_indices] = y
    iters[active_indices] = loc_iters
    brent_flags[active_indices] = loc_brent
    return ytms, iters, brent_flags


def _numpy_ytm_solve_chunked(
    batch: CashFlowBatch,
    target_dirty: NDArray[np.float64],
    active_mask: NDArray[np.bool_],
    *,
    chunk_size: int = 16384,
) -> tuple[NDArray[np.float64], NDArray[np.int32], NDArray[np.int8]]:
    """Run vectorized Newton YTM in L3-cache-friendly row slices trimmed to local max_len."""
    n = len(batch.bonds)
    if n <= chunk_size:
        return _numpy_ytm_solve_batch(batch, target_dirty, active_mask)

    ytms = np.zeros(n, dtype=np.float64)
    iters = np.zeros(n, dtype=np.int32)
    brent_flags = np.zeros(n, dtype=np.int8)

    for start in range(0, n, chunk_size):
        end = min(n, start + chunk_size)
        sub_len = int(np.max(batch.lengths[start:end])) if end > start else 1
        sub_len = max(1, sub_len)
        sub_batch = CashFlowBatch(
            bonds=batch.bonds[start:end],
            settlement_dates=batch.settlement_dates[start:end],
            times=batch.times[start:end, :sub_len],
            amounts=batch.amounts[start:end, :sub_len],
            mask=batch.mask[start:end, :sub_len],
            lengths=batch.lengths[start:end],
            eff_freqs=batch.eff_freqs[start:end],
            accrued=batch.accrued[start:end],
            raw_rows=batch.raw_rows[start:end],
            tbill_indices=(),
        )
        y_s, it_s, br_s = _numpy_ytm_solve_batch(
            sub_batch, target_dirty[start:end], active_mask[start:end]
        )
        ytms[start:end] = y_s
        iters[start:end] = it_s
        brent_flags[start:end] = br_s

    return ytms, iters, brent_flags


class NumpyBackend(PricingBackend):
    """Vectorized NumPy Struct-of-Arrays (SoA) batch pricing backend."""

    name = "numpy"

    def price_single(
        self,
        bond: TermSheet,
        settlement_date: date,
        *,
        ytm: float | None = None,
        clean_price: float | None = None,
        dirty_price: float | None = None,
        use_cache: bool = True,
    ) -> PricingResult:
        if bond.coupon_type == CouponType.TBILL_DISCOUNT:
            mkt_p = clean_price if clean_price is not None else dirty_price
            return price_tbill(bond, settlement_date, ytm=ytm, price=mkt_p)

        if ytm is not None:
            q_src = "yield"
            bres = self.price_batch([bond], [settlement_date], ytms=[ytm], use_cache=use_cache)
        elif clean_price is not None:
            q_src = "clean_price"
            bres = self.price_batch(
                [bond], [settlement_date], clean_prices=[clean_price], use_cache=use_cache
            )
        elif dirty_price is not None:
            q_src = "dirty_price"
            bres = self.price_batch(
                [bond], [settlement_date], dirty_prices=[dirty_price], use_cache=use_cache
            )
        else:
            raise ValidationError("price_bond requires one of ytm, clean_price, or dirty_price")
        return _batch_to_single_result(bond, settlement_date, bres, q_src)

    def price_batch(
        self,
        bonds: Sequence[TermSheet],
        settlement_dates: Sequence[date] | date,
        *,
        ytms: Sequence[float] | NDArray[np.float64] | None = None,
        clean_prices: Sequence[float] | NDArray[np.float64] | None = None,
        dirty_prices: Sequence[float] | NDArray[np.float64] | None = None,
        precomputed: CashFlowBatch | None = None,
        compute_risk: bool = True,
        use_cache: bool = True,
    ) -> BatchPricingResult:
        batch = (
            precomputed
            if precomputed is not None
            else prepare_cashflow_batch(bonds, settlement_dates, use_cache=use_cache)
        )
        n = len(batch.bonds)
        mode, vals = _validate_batch_quotes(n, ytms, clean_prices, dirty_prices)
        non_tbill = np.ones(n, dtype=np.bool_)
        for idx in batch.tbill_indices:
            non_tbill[idx] = False

        acc_out = batch.accrued.copy()
        iters_out = np.zeros(n, dtype=np.int32)
        brent_out = np.zeros(n, dtype=np.int8)
        mac_out = np.zeros(n, dtype=np.float64)
        mod_out = np.zeros(n, dtype=np.float64)
        conv_out = np.zeros(n, dtype=np.float64)
        dv01_out = np.zeros(n, dtype=np.float64)
        elas_out = np.zeros(n, dtype=np.float64)

        if mode == "yield":
            ytms_out = vals.copy()
            base = 1.0 + np.where(non_tbill, ytms_out, 0.0) / batch.eff_freqs
            if np.any(base[non_tbill] <= 0.0):
                bad_idx = int(np.flatnonzero(non_tbill & (base <= 0.0))[0])
                raise ValidationError(
                    f"Yield {ytms_out[bad_idx]} violates domain 1 + y/f > 0 "
                    f"(f={batch.eff_freqs[bad_idx]})"
                )
            exps = -batch.eff_freqs[:, None] * batch.times
            pv = np.where(batch.mask > 0.0, batch.amounts * np.power(base[:, None], exps), 0.0)
            dirty_out = np.sum(pv, axis=1)
            clean_out = dirty_out - acc_out
        else:
            if mode == "clean_price":
                clean_out = vals.copy()
                dirty_out = vals + acc_out
            else:
                dirty_out = vals.copy()
                clean_out = vals - acc_out
            ytms_out, iters_out, brent_out = _numpy_ytm_solve_chunked(batch, dirty_out, non_tbill)
            base = 1.0 + np.where(non_tbill, ytms_out, 0.0) / batch.eff_freqs
            pv = np.where(
                batch.mask > 0.0,
                batch.amounts * np.power(base[:, None], -batch.eff_freqs[:, None] * batch.times),
                0.0,
            )

        if compute_risk and np.any(non_tbill):
            inv_f = 1.0 / batch.eff_freqs
            weighted_t = np.sum(batch.times * pv, axis=1)
            conv_sum = np.sum(batch.times * (batch.times + inv_f[:, None]) * pv, axis=1)
            safe_d = np.where(non_tbill & (dirty_out > 0.0), dirty_out, 1.0)
            mac_raw = weighted_t / safe_d
            mod_raw = mac_raw / base
            valid = non_tbill & (dirty_out > 0.0)
            mac_out = np.where(valid, mac_raw, 0.0)
            mod_out = np.where(valid, mod_raw, 0.0)
            conv_out = np.where(valid, (conv_sum / safe_d) / (base * base), 0.0)
            dv01_out = np.where(valid, mod_raw * dirty_out * 0.0001, 0.0)
            elas_out = np.where(valid, -mod_raw * ytms_out, 0.0)

        if batch.tbill_indices:
            _overlay_tbills(
                batch,
                mode,
                vals,
                clean_out,
                dirty_out,
                acc_out,
                ytms_out,
                mac_out,
                mod_out,
                conv_out,
                dv01_out,
                elas_out,
                iters_out,
            )

        return BatchPricingResult(
            clean_prices=clean_out,
            dirty_prices=dirty_out,
            accrued_interests=acc_out,
            ytms=ytms_out,
            macaulay_durations=mac_out,
            modified_durations=mod_out,
            convexities=conv_out,
            dv01s=dv01_out,
            yield_elasticities=elas_out,
            ytm_iterations=iters_out,
            brent_fallbacks=brent_out,
            backend_used=self.name,
        )


class NumbaBackend(PricingBackend):
    """Numba @njit(cache=True) compiled batch and single-bond pricing backend."""

    name = "numba"

    def price_single(
        self,
        bond: TermSheet,
        settlement_date: date,
        *,
        ytm: float | None = None,
        clean_price: float | None = None,
        dirty_price: float | None = None,
        use_cache: bool = True,
    ) -> PricingResult:
        if bond.coupon_type == CouponType.TBILL_DISCOUNT:
            mkt_p = clean_price if clean_price is not None else dirty_price
            return price_tbill(bond, settlement_date, ytm=ytm, price=mkt_p)

        if ytm is not None:
            q_src = "yield"
            bres = self.price_batch([bond], [settlement_date], ytms=[ytm], use_cache=use_cache)
        elif clean_price is not None:
            q_src = "clean_price"
            bres = self.price_batch(
                [bond], [settlement_date], clean_prices=[clean_price], use_cache=use_cache
            )
        elif dirty_price is not None:
            q_src = "dirty_price"
            bres = self.price_batch(
                [bond], [settlement_date], dirty_prices=[dirty_price], use_cache=use_cache
            )
        else:
            raise ValidationError("price_bond requires one of ytm, clean_price, or dirty_price")
        return _batch_to_single_result(bond, settlement_date, bres, q_src)

    def price_batch(
        self,
        bonds: Sequence[TermSheet],
        settlement_dates: Sequence[date] | date,
        *,
        ytms: Sequence[float] | NDArray[np.float64] | None = None,
        clean_prices: Sequence[float] | NDArray[np.float64] | None = None,
        dirty_prices: Sequence[float] | NDArray[np.float64] | None = None,
        precomputed: CashFlowBatch | None = None,
        compute_risk: bool = True,
        use_cache: bool = True,
    ) -> BatchPricingResult:
        if not NUMBA_AVAILABLE:  # pragma: no cover
            return NumpyBackend().price_batch(
                bonds,
                settlement_dates,
                ytms=ytms,
                clean_prices=clean_prices,
                dirty_prices=dirty_prices,
                precomputed=precomputed,
                compute_risk=compute_risk,
                use_cache=use_cache,
            )

        batch = (
            precomputed
            if precomputed is not None
            else prepare_cashflow_batch(bonds, settlement_dates, use_cache=use_cache)
        )
        n = len(batch.bonds)
        mode, vals = _validate_batch_quotes(n, ytms, clean_prices, dirty_prices)
        non_tbill = np.ones(n, dtype=np.bool_)
        for idx in batch.tbill_indices:
            non_tbill[idx] = False

        clean_out = np.zeros(n, dtype=np.float64)
        dirty_out = np.zeros(n, dtype=np.float64)
        acc_out = batch.accrued.copy()
        ytms_out = np.zeros(n, dtype=np.float64)
        mac_out = np.zeros(n, dtype=np.float64)
        mod_out = np.zeros(n, dtype=np.float64)
        conv_out = np.zeros(n, dtype=np.float64)
        dv01_out = np.zeros(n, dtype=np.float64)
        elas_out = np.zeros(n, dtype=np.float64)
        iters_out = np.zeros(n, dtype=np.int32)
        brent_out = np.zeros(n, dtype=np.int8)

        lengths_eff = np.where(non_tbill, batch.lengths, 0).astype(np.int32)

        if mode == "yield":
            ytms_out = np.ascontiguousarray(vals, dtype=np.float64)
            base_chk = 1.0 + np.where(non_tbill, ytms_out, 0.0) / batch.eff_freqs
            if np.any(base_chk[non_tbill] <= 0.0):
                bad_idx = int(np.flatnonzero(non_tbill & (base_chk <= 0.0))[0])
                raise ValidationError(
                    f"Yield {ytms_out[bad_idx]} violates domain 1 + y/f > 0 "
                    f"(f={batch.eff_freqs[bad_idx]})"
                )
            if compute_risk:
                numba_risk_batch(
                    batch.times,
                    batch.amounts,
                    lengths_eff,
                    batch.eff_freqs,
                    acc_out,
                    ytms_out,
                    clean_out,
                    dirty_out,
                    mac_out,
                    mod_out,
                    conv_out,
                    dv01_out,
                    elas_out,
                )
            else:
                numba_price_batch(
                    batch.times,
                    batch.amounts,
                    lengths_eff,
                    batch.eff_freqs,
                    acc_out,
                    ytms_out,
                    clean_out,
                    dirty_out,
                )
        else:
            if mode == "clean_price":
                clean_out = vals.copy()
                dirty_out = vals + acc_out
            else:
                dirty_out = vals.copy()
                clean_out = vals - acc_out

            ok_out = np.zeros(n, dtype=np.int8)
            targets_eff = np.where(non_tbill, dirty_out, 1.0)
            numba_ytm_batch(
                batch.times,
                batch.amounts,
                lengths_eff,
                batch.eff_freqs,
                targets_eff,
                1e-12,
                50,
                ytms_out,
                iters_out,
                brent_out,
                ok_out,
            )
            failed_rows = np.flatnonzero(non_tbill & (ok_out == 0))
            if len(failed_rows) > 0:
                bad_i = int(failed_rows[0])
                raise ConvergenceError(
                    f"YTM solver failed for {batch.bonds[bad_i].bond_id} "
                    f"at target_dirty={dirty_out[bad_i]}",
                    diagnostics={
                        "bond_id": batch.bonds[bad_i].bond_id,
                        "target_dirty": float(dirty_out[bad_i]),
                    },
                )
            if compute_risk:
                tmp_clean = np.zeros(n, dtype=np.float64)
                tmp_dirty = np.zeros(n, dtype=np.float64)
                numba_risk_batch(
                    batch.times,
                    batch.amounts,
                    lengths_eff,
                    batch.eff_freqs,
                    acc_out,
                    ytms_out,
                    tmp_clean,
                    tmp_dirty,
                    mac_out,
                    mod_out,
                    conv_out,
                    dv01_out,
                    elas_out,
                )

        if batch.tbill_indices:
            _overlay_tbills(
                batch,
                mode,
                vals,
                clean_out,
                dirty_out,
                acc_out,
                ytms_out,
                mac_out,
                mod_out,
                conv_out,
                dv01_out,
                elas_out,
                iters_out,
            )

        return BatchPricingResult(
            clean_prices=clean_out,
            dirty_prices=dirty_out,
            accrued_interests=acc_out,
            ytms=ytms_out,
            macaulay_durations=mac_out,
            modified_durations=mod_out,
            convexities=conv_out,
            dv01s=dv01_out,
            yield_elasticities=elas_out,
            ytm_iterations=iters_out,
            brent_fallbacks=brent_out,
            backend_used=self.name,
        )


BACKEND_REGISTRY: Registry[PricingBackend] = Registry("pricing_backend")
BACKEND_REGISTRY.register("scalar", ScalarBackend())
BACKEND_REGISTRY.register("numpy", NumpyBackend())
BACKEND_REGISTRY.register("numba", NumbaBackend())


def default_batch_backend_name() -> str:
    """Return default batch execution backend ('numba' when available else 'numpy')."""
    return "numba" if NUMBA_AVAILABLE else "numpy"


def resolve_backend(
    backend: str | None = None,
    *,
    batch: bool = False,
) -> PricingBackend:
    """Resolve PricingBackend from explicit arg, BONDSMITH_BACKEND env, or mode default."""
    chosen = backend.strip().lower() if backend is not None and backend.strip() else None
    if chosen is None:
        env_val = os.getenv("BONDSMITH_BACKEND", "").strip().lower()
        chosen = env_val if env_val else (default_batch_backend_name() if batch else "scalar")
    return BACKEND_REGISTRY.get(chosen)


def price_batch(
    bonds: Sequence[TermSheet],
    settlement_dates: Sequence[date] | date,
    *,
    ytms: Sequence[float] | NDArray[np.float64] | None = None,
    clean_prices: Sequence[float] | NDArray[np.float64] | None = None,
    dirty_prices: Sequence[float] | NDArray[np.float64] | None = None,
    backend: str | None = None,
    precomputed: CashFlowBatch | None = None,
    compute_risk: bool = True,
    use_cache: bool = True,
) -> BatchPricingResult:
    """Batch-price bonds using resolved backend (defaults to numba if available else numpy)."""
    strategy = resolve_backend(backend, batch=True)
    return strategy.price_batch(
        bonds,
        settlement_dates,
        ytms=ytms,
        clean_prices=clean_prices,
        dirty_prices=dirty_prices,
        precomputed=precomputed,
        compute_risk=compute_risk,
        use_cache=use_cache,
    )
