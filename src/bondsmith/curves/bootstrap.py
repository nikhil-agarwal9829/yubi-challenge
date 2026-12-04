"""Par-yield and fixed-income instrument curve bootstrapping."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from datetime import date, timedelta

from bondsmith.conventions import DAY_COUNT_REGISTRY
from bondsmith.conventions.day_count import add_months
from bondsmith.curves.interpolation import (
    INTERPOLATION_REGISTRY,
    evaluate_discount_factor,
)
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ConvergenceError, ValidationError
from bondsmith.domain.models import Curve, CurvePoint, TermSheet
from bondsmith.pricing.scalar import extract_remaining_cashflows_and_times


def _brent_root(
    func: Callable[[float], float],
    lo: float,
    hi: float,
    tol: float = 1e-13,
    max_iter: int = 120,
) -> float:
    """Deterministic 1D Brent-bisection safeguard solver on a bracketed root."""
    fa = float(func(lo))
    fb = float(func(hi))
    if abs(fa) <= tol:
        return lo
    if abs(fb) <= tol:
        return hi
    if fa * fb > 0.0:
        raise ConvergenceError(f"Bootstrap root not bracketed on [{lo}, {hi}]: f=({fa}, {fb})")

    a, b = lo, hi
    c, fc = a, fa
    d = b - a
    e = d
    for _ in range(max_iter):
        if (fb > 0.0 and fc > 0.0) or (fb < 0.0 and fc < 0.0):
            c, fc = a, fa
            d = b - a
            e = d
        if abs(fc) < abs(fb):
            a, b, c = b, c, b
            fa, fb, fc = fb, fc, fb
        tol1 = 2.0 * 2.220446049250313e-16 * abs(b) + 0.5 * tol
        xm = 0.5 * (c - b)
        if abs(xm) <= tol1 or abs(fb) <= 1e-14:
            return b
        if abs(e) >= tol1 and abs(fa) > abs(fb):
            s = fb / fa
            if a == c:
                p = 2.0 * xm * s
                q = 1.0 - s
            else:
                q = fa / fc
                r = fb / fc
                p = s * (2.0 * xm * q * (q - r) - (b - a) * (r - 1.0))
                q = (q - 1.0) * (r - 1.0) * (s - 1.0)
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
        b = b + d if abs(d) > tol1 else b + math.copysign(tol1, xm)
        fb = float(func(b))
    return b


_TENOR_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([DWMY])\s*$", re.IGNORECASE)


def _tenor_to_maturity_date(as_of_date: date, tenor: str | None, tenor_years: float) -> date:
    """Resolve exact calendar maturity date from tenor label or year fraction."""
    if tenor:
        m = _TENOR_RE.match(tenor)
        if m:
            val = float(m.group(1))
            unit = m.group(2).upper()
            if unit == "D":
                return as_of_date + timedelta(days=max(1, round(val)))
            if unit == "W":
                return as_of_date + timedelta(days=max(1, round(val * 7.0)))
            if unit == "M":
                return add_months(as_of_date, max(1, round(val)))
            months_total = max(1, round(val * 12.0))
            return add_months(as_of_date, months_total)
    approx_months = tenor_years * 12.0
    if approx_months >= 1.0 and abs(approx_months - round(approx_months)) < 1e-4:
        return add_months(as_of_date, round(approx_months))
    return as_of_date + timedelta(days=max(1, round(tenor_years * 365.0)))


def _par_instrument_schedule(
    as_of_date: date,
    tenor: str | None,
    tenor_years: float,
    par_yield: float,
    frequency: int,
    day_count: str,
    business_day_convention: str,
    calendar: str,
) -> tuple[float, list[float], list[float], bool]:
    """Build real dated schedule (t_knot, times, amounts, is_short_deposit) for par pillar."""
    mat = _tenor_to_maturity_date(as_of_date, tenor, tenor_years)
    dt_single = 1.0 / float(max(1, frequency))
    if tenor_years <= dt_single + 1e-12 or frequency <= 0:
        dcc = DAY_COUNT_REGISTRY.get(day_count)
        t_mm = dcc.year_fraction(as_of_date, mat)
        if t_mm <= 0.0:
            t_mm = tenor_years
        return t_mm, [t_mm], [1.0 + par_yield * t_mm], True

    par_bond = TermSheet(
        bond_id=f"PAR_{tenor or tenor_years}",
        face_value=1.0,
        issue_date=as_of_date,
        maturity_date=mat,
        coupon_type=CouponType.FIXED,
        coupon_rate=max(0.0, par_yield),
        frequency=frequency,
        day_count=day_count,
        business_day_convention=business_day_convention,
        calendar=calendar,
    )
    if par_yield >= 0.0:
        times, amounts, _ = extract_remaining_cashflows_and_times(par_bond, as_of_date)
        return times[-1], times, amounts, False
    # Support negative par yields analytically on the same canonical schedule
    from bondsmith.schedule import generate_schedule

    cfs = generate_schedule(par_bond, settlement_date=as_of_date)
    times, _, _ = extract_remaining_cashflows_and_times(par_bond, as_of_date, schedule=cfs)
    neg_amounts = [
        par_yield * cf.dcf + cf.principal_amount for cf in cfs if cf.payment_date > as_of_date
    ]
    return times[-1], times, neg_amounts, False


def par_coupon_schedule_times(tenor_years: float, frequency: int) -> list[float]:
    """Generate backward-stepped coupon year fractions ending at tenor_years."""
    if tenor_years <= 0.0:
        raise ValidationError(f"tenor_years must be > 0, got {tenor_years}")
    if frequency <= 0:
        return [tenor_years]
    dt = 1.0 / float(frequency)
    if tenor_years <= dt + 1e-12:
        return [tenor_years]
    times: list[float] = []
    cur = tenor_years
    while cur > 1e-10:
        times.append(cur)
        cur -= dt
    times.reverse()
    return times


def price_par_schedule(
    tenor_years: float,
    par_yield: float,
    frequency: int,
    tenors: Sequence[float],
    zero_rates: Sequence[float],
    discount_factors: Sequence[float],
    interpolation: str,
    *,
    as_of_date: date | None = None,
    tenor: str | None = None,
    day_count: str = "30/360_US",
    business_day_convention: str = "Unadjusted",
    calendar: str = "WeekendsOnly",
) -> float:
    """Evaluate dirty/clean price (= 1.0 at exact par) on the curve using real dated schedules."""
    if as_of_date is not None:
        _, c_times, c_amts, _ = _par_instrument_schedule(
            as_of_date,
            tenor,
            tenor_years,
            par_yield,
            frequency,
            day_count,
            business_day_convention,
            calendar,
        )
        return sum(
            amt * evaluate_discount_factor(tk, tenors, zero_rates, discount_factors, interpolation)
            for tk, amt in zip(c_times, c_amts, strict=True)
        )

    c_times = par_coupon_schedule_times(tenor_years, frequency)
    if len(c_times) == 1 and tenor_years <= (1.0 / float(max(1, frequency))) + 1e-12:
        df = evaluate_discount_factor(
            tenor_years, tenors, zero_rates, discount_factors, interpolation
        )
        return (1.0 + par_yield * tenor_years) * df

    prev = 0.0
    pv = 0.0
    for idx, t_k in enumerate(c_times):
        dt = t_k - prev
        amt = par_yield * dt + (1.0 if idx == len(c_times) - 1 else 0.0)
        df = evaluate_discount_factor(t_k, tenors, zero_rates, discount_factors, interpolation)
        pv += amt * df
        prev = t_k
    return pv


def bootstrap_curve(
    points: Sequence[CurvePoint],
    *,
    interpolation: str = "monotone_convex",
    frequency: int = 2,
    day_count: str = "30/360_US",
    business_day_convention: str = "Unadjusted",
    calendar: str = "WeekendsOnly",
    curve_id: str | None = None,
    as_of_date: date | None = None,
    prefer_par: bool = True,
) -> Curve:
    """Bootstrap zero rates and discount factors from par yields, zero rates, or DFs.

    Conventions for par-yield bootstrapping (`par_yield` present and `prefer_par=True`):
    Each par pillar is constructed as a canonical `TermSheet` issued on `as_of_date` with
    `(day_count, frequency, business_day_convention, calendar)` (defaulting to semi-annual
    `30/360_US` Unadjusted sovereign par convention) and evaluated via the real schedule
    engine (`extract_remaining_cashflows_and_times`). Thus any par bond sharing the curve's
    conventions reprices off the resulting curve to `100.0` within `< 1e-10`.
    """
    if not points:
        raise ValidationError("bootstrap_curve requires at least one CurvePoint")

    INTERPOLATION_REGISTRY.get(interpolation)
    sorted_pts = sorted(points, key=lambda p: p.tenor_years)
    tenors_in = [p.tenor_years for p in sorted_pts]
    if len(tenors_in) != len(set(tenors_in)):
        raise ValidationError("Duplicate tenor_years in curve points")

    resolved_as_of = as_of_date or sorted_pts[0].as_of_date
    resolved_id = curve_id or sorted_pts[0].curve_id

    tenors: list[float] = []
    zero_rates: list[float] = []
    dfs: list[float] = []
    out_points: list[CurvePoint] = []
    par_flags: list[bool] = []
    par_schedules: list[tuple[list[float], list[float]] | None] = []

    for pt in sorted_pts:
        t = pt.tenor_years
        use_par = pt.par_yield is not None and (
            prefer_par or (pt.discount_factor is None and pt.zero_rate is None)
        )
        if use_par and pt.par_yield is not None:
            par = pt.par_yield
            t_knot, c_times, c_amts, is_short = _par_instrument_schedule(
                resolved_as_of,
                pt.tenor,
                t,
                par,
                frequency,
                day_count,
                business_day_convention,
                calendar,
            )
            t = t_knot
            par_flags.append(not is_short)
            par_schedules.append((c_times, c_amts))
            if is_short:
                denom = c_amts[0]
                if denom <= 0.0:
                    raise ValidationError(f"Negative discount denominator at tenor={t}: {denom}")
                df = 1.0 / denom
                z = -math.log(df) / t
            else:
                prior_max = tenors[-1] if tenors else 0.0
                if all(tk <= prior_max + 1e-12 for tk in c_times[:-1]):
                    pv_prev = sum(
                        amt * evaluate_discount_factor(tk, tenors, zero_rates, dfs, interpolation)
                        for tk, amt in zip(c_times[:-1], c_amts[:-1], strict=True)
                    )
                    df = (1.0 - pv_prev) / c_amts[-1]
                    if df <= 0.0:
                        raise ConvergenceError(
                            f"Non-positive bootstrapped DF={df} at tenor={t}, par={par}"
                        )
                    z = -math.log(df) / t
                else:
                    idx_pos = len(tenors)
                    tenors.append(t)
                    zero_rates.append(par)
                    dfs.append(math.exp(-par * t))

                    def _err(
                        cand_z: float,
                        *,
                        _pos: int = idx_pos,
                        _t: float = t,
                        _ct: list[float] = c_times,
                        _ca: list[float] = c_amts,
                    ) -> float:
                        zero_rates[_pos] = cand_z
                        dfs[_pos] = math.exp(-cand_z * _t)
                        pv = sum(
                            amt
                            * evaluate_discount_factor(tk, tenors, zero_rates, dfs, interpolation)
                            for tk, amt in zip(_ct, _ca, strict=True)
                        )
                        return pv - 1.0

                    z = _brent_root(_err, -0.25, 0.75, tol=1e-13)
                    df = math.exp(-z * t)
                    zero_rates.pop()
                    dfs.pop()
                    tenors.pop()
        elif pt.discount_factor is not None:
            df = pt.discount_factor
            z = -math.log(df) / t
            par_flags.append(False)
            par_schedules.append(None)
        elif pt.zero_rate is not None:
            z = pt.zero_rate
            df = math.exp(-z * t)
            par_flags.append(False)
            par_schedules.append(None)
        else:
            raise ValidationError(f"CurvePoint at tenor={t} has no rate or discount factor")

        tenors.append(t)
        zero_rates.append(z)
        dfs.append(df)

    # Outer Gauss-Seidel refinement for non-local interpolators (monotone_convex, cubic spline)
    if interpolation not in ("log_linear_df", "linear_zero") and len(sorted_pts) > 2:
        for _sweep in range(12):
            max_err = 0.0
            for idx, (is_cpn_par, sched) in enumerate(zip(par_flags, par_schedules, strict=True)):
                if not is_cpn_par or sched is None:
                    continue
                t = tenors[idx]
                c_times, c_amts = sched

                def _refine_err(
                    cand_z: float,
                    *,
                    _pos: int = idx,
                    _t: float = t,
                    _ct: list[float] = c_times,
                    _ca: list[float] = c_amts,
                ) -> float:
                    zero_rates[_pos] = cand_z
                    dfs[_pos] = math.exp(-cand_z * _t)
                    pv = sum(
                        amt * evaluate_discount_factor(tk, tenors, zero_rates, dfs, interpolation)
                        for tk, amt in zip(_ct, _ca, strict=True)
                    )
                    return pv - 1.0

                cur_err = abs(_refine_err(zero_rates[idx]))
                max_err = max(max_err, cur_err)
                if cur_err > 1e-12:
                    z_cur = zero_rates[idx]
                    z_ref = _brent_root(_refine_err, z_cur - 0.15, z_cur + 0.15, tol=1e-13)
                    zero_rates[idx] = z_ref
                    dfs[idx] = math.exp(-z_ref * t)
            if max_err <= 1e-12:
                break

    for pt, t, z, df in zip(sorted_pts, tenors, zero_rates, dfs, strict=True):
        out_points.append(
            CurvePoint(
                curve_id=resolved_id,
                as_of_date=resolved_as_of,
                tenor=pt.tenor,
                tenor_years=t,
                par_yield=pt.par_yield,
                zero_rate=z,
                discount_factor=df,
                passthrough=dict(pt.passthrough),
            )
        )

    return Curve(
        curve_id=resolved_id,
        as_of_date=resolved_as_of,
        interpolation=interpolation,
        day_count=day_count,
        points=out_points,
    )


def bootstrap_from_bonds(
    instruments: Sequence[tuple[TermSheet, float]],
    as_of_date: date,
    *,
    is_dirty_price: bool = True,
    interpolation: str = "log_linear_df",
    day_count: str = "ACT/365F",
    curve_id: str = "BOND_BOOTSTRAP",
) -> Curve:
    """Bootstrap zero curve directly from (TermSheet, market_price) T-bills and G-Secs.

    Instruments are sorted ascending by final remaining cashflow year fraction t_end.
    For each pillar instrument, solves zero_rate(t_end) so the interpolated zero curve
    reprices the instrument exactly to target_dirty_price within < 1e-11.
    """
    if not instruments:
        raise ValidationError("bootstrap_from_bonds requires at least one instrument")
    INTERPOLATION_REGISTRY.get(interpolation)

    prepared: list[tuple[float, list[float], list[float], float, str]] = []
    for bond, px in instruments:
        times, amounts, accrued = extract_remaining_cashflows_and_times(bond, as_of_date)
        if not times:
            raise ValidationError(
                f"Bond {bond.bond_id} has no remaining cash flows on {as_of_date}"
            )
        target_dirty = float(px) if is_dirty_price else float(px) + accrued
        prepared.append((times[-1], times, amounts, target_dirty, bond.bond_id))

    prepared.sort(key=lambda item: item[0])

    tenors: list[float] = []
    zero_rates: list[float] = []
    dfs: list[float] = []
    out_points: list[CurvePoint] = []

    for t_end, times, amounts, target_dirty, bond_id in prepared:
        if tenors and abs(t_end - tenors[-1]) <= 1e-9:
            raise ValidationError(
                f"Duplicate maturity pillar {t_end:.6f}y in bootstrap_from_bonds ({bond_id})"
            )
        idx_pos = len(tenors)
        tenors.append(t_end)
        zero_rates.append(0.06)
        dfs.append(math.exp(-0.06 * t_end))

        def _pv_err(
            cand_z: float,
            *,
            _pos: int = idx_pos,
            _tend: float = t_end,
            _times: list[float] = times,
            _amts: list[float] = amounts,
            _target: float = target_dirty,
        ) -> float:
            zero_rates[_pos] = cand_z
            dfs[_pos] = math.exp(-cand_z * _tend)
            pv = 0.0
            for tk, amt in zip(_times, _amts, strict=True):
                df_k = evaluate_discount_factor(tk, tenors, zero_rates, dfs, interpolation)
                pv += amt * df_k
            return pv - _target

        z_sol = _brent_root(_pv_err, -0.25, 0.75, tol=1e-13)
        df_sol = math.exp(-z_sol * t_end)
        zero_rates[idx_pos] = z_sol
        dfs[idx_pos] = df_sol

    if interpolation not in ("log_linear_df", "linear_zero") and len(prepared) > 2:
        for _sweep in range(12):
            max_err = 0.0
            for idx_pos, (t_end, times, amounts, target_dirty, _) in enumerate(prepared):

                def _pv_ref(
                    cand_z: float,
                    *,
                    _pos: int = idx_pos,
                    _tend: float = t_end,
                    _times: list[float] = times,
                    _amts: list[float] = amounts,
                    _target: float = target_dirty,
                ) -> float:
                    zero_rates[_pos] = cand_z
                    dfs[_pos] = math.exp(-cand_z * _tend)
                    pv = 0.0
                    for tk, amt in zip(_times, _amts, strict=True):
                        pv += amt * evaluate_discount_factor(
                            tk, tenors, zero_rates, dfs, interpolation
                        )
                    return pv - _target

                cur_err = abs(_pv_ref(zero_rates[idx_pos]))
                max_err = max(max_err, cur_err)
                if cur_err > 1e-11:
                    z_cur = zero_rates[idx_pos]
                    z_ref = _brent_root(_pv_ref, z_cur - 0.15, z_cur + 0.15, tol=1e-13)
                    zero_rates[idx_pos] = z_ref
                    dfs[idx_pos] = math.exp(-z_ref * t_end)
            if max_err <= 1e-11:
                break

    for (t_end, _, _, _, _), z_sol, df_sol in zip(prepared, zero_rates, dfs, strict=True):
        out_points.append(
            CurvePoint(
                curve_id=curve_id,
                as_of_date=as_of_date,
                tenor_years=t_end,
                zero_rate=z_sol,
                discount_factor=df_sol,
            )
        )

    return Curve(
        curve_id=curve_id,
        as_of_date=as_of_date,
        interpolation=interpolation,
        day_count=day_count,
        points=out_points,
    )
