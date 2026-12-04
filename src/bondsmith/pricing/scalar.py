"""Scalar reference bond pricing engine (accrued interest, dirty/clean price)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from bondsmith.conventions import DAY_COUNT_REGISTRY
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import CashFlow, Curve, PricingResult, TermSheet
from bondsmith.pricing.tbill import price_tbill
from bondsmith.schedule.cashflows import FastCashFlow, generate_schedule_fast


def _date_from_m0(m0: int, day: int) -> date:
    yr, mo0 = divmod(m0, 12)
    return date(yr, mo0 + 1, day)


def _try_fast_regular_schedule(
    bond: TermSheet,
    settlement_date: date,
) -> tuple[list[float], list[float], float] | None:
    """O(remaining) regular fixed-coupon schedule extraction without CashFlow allocations."""
    if (
        bond.coupon_type != CouponType.FIXED
        or bond.frequency not in (1, 2, 4, 12)
        or bond.business_day_convention != "Unadjusted"
        or bond.preset is not None
        or (bond.dated_date is not None and bond.dated_date != bond.issue_date)
        or bond.first_coupon_date is not None
        or bond.penultimate_coupon_date is not None
        or bond.ex_coupon_days != 0
        or bond.record_date_days is not None
        or bond.end_of_month
        or bond.amortisation_schedule is not None
        or bond.day_count not in ("30/360_US", "30E/360", "ACT/365F", "ACT/360")
        or settlement_date >= bond.maturity_date
    ):
        return None

    issue = bond.issue_date
    mat = bond.maturity_date
    if issue.day > 28 or mat.day != issue.day:
        return None

    step = 12 // bond.frequency
    total_months = (mat.year - issue.year) * 12 + (mat.month - issue.month)
    if total_months <= 0 or total_months % step != 0:
        return None

    n_periods = total_months // step
    day = issue.day
    anchor_m0 = issue.year * 12 + (issue.month - 1)
    settle_m0 = settlement_date.year * 12 + (settlement_date.month - 1)

    j_first = max(0, (settle_m0 - anchor_m0) // step - 1)
    while (
        j_first < n_periods
        and _date_from_m0(anchor_m0 + (j_first + 1) * step, day) <= settlement_date
    ):
        j_first += 1
    if j_first >= n_periods:
        return None

    a_cur = _date_from_m0(anchor_m0 + j_first * step, day)
    cpn_rate = float(bond.coupon_rate or 0.0)
    face = float(bond.face_value)
    redemption = float(bond.redemption_value if bond.redemption_value is not None else face)
    is_30_360 = bond.day_count.startswith("30")
    denom = 360.0 if bond.day_count == "ACT/360" else 365.0

    if settlement_date <= issue:
        accrued = 0.0
        dt_acc = 0.0
    elif is_30_360:
        dt_acc = DAY_COUNT_REGISTRY.get(bond.day_count).year_fraction(
            a_cur, settlement_date, freq=bond.frequency
        )
        accrued = cpn_rate * face * dt_acc
    else:
        dt_acc = (settlement_date - a_cur).days / denom
        accrued = cpn_rate * face * dt_acc

    times: list[float] = []
    amounts: list[float] = []
    cum_t = 0.0
    if is_30_360:
        period_dcf = 1.0 / bond.frequency
        cpn_amt = cpn_rate * face * period_dcf
        dt_first = max(0.0, period_dcf - dt_acc)
        cum_t = dt_first
        n_rem = n_periods - j_first
        for r_idx in range(n_rem):
            if r_idx > 0:
                cum_t += period_dcf
            amt = cpn_amt + (redemption if r_idx == n_rem - 1 else 0.0)
            if amt != 0.0:
                times.append(cum_t)
                amounts.append(amt)
    else:
        prev_d = settlement_date
        for j in range(j_first, n_periods):
            a_j = _date_from_m0(anchor_m0 + j * step, day)
            b_j = _date_from_m0(anchor_m0 + (j + 1) * step, day)
            cpn_amt = cpn_rate * face * ((b_j - a_j).days / denom)
            amt = cpn_amt + (redemption if j == n_periods - 1 else 0.0)
            dt = (
                ((b_j - a_j).days / denom) - dt_acc if j == j_first else (b_j - prev_d).days / denom
            )
            cum_t += max(0.0, dt)
            if amt != 0.0:
                times.append(cum_t)
                amounts.append(amt)
            prev_d = b_j

    return times, amounts, accrued


def compute_accrued_interest(
    bond: TermSheet,
    settlement_date: date,
    *,
    schedule: Sequence[CashFlow | FastCashFlow] | None = None,
) -> float:
    """Compute accrued interest for a bond at settlement_date.

    - Zero-coupon and T-bills: 0.0.
    - Regular/stub periods:
      - ACT/ACT ICMA: coupon_amount * DCF(last, settle, ref_start, ref_end)
        / DCF(last, next, ref_start, ref_end)
      - Other conventions: coupon_rate * remaining_notional * DCF(last, settle)
    - Ex-dividend / record-date period: negative accrued -(coupon_amount - cum_accrued).
    """
    if bond.coupon_type in (CouponType.ZERO, CouponType.TBILL_DISCOUNT) or bond.frequency == 0:
        return 0.0

    start_anchor = bond.dated_date if bond.dated_date is not None else bond.issue_date
    if settlement_date <= start_anchor:
        return 0.0

    cfs: Sequence[CashFlow | FastCashFlow] = (
        schedule
        if schedule is not None
        else generate_schedule_fast(bond, settlement_date=settlement_date)
    )
    dcc = DAY_COUNT_REGISTRY.get(bond.day_count)

    # Track outstanding notional prior to each period
    notional = bond.face_value
    redemption_total = float(
        bond.redemption_value if bond.redemption_value is not None else bond.face_value
    )

    for cf in cfs:
        if cf.payment_date > settlement_date:
            acc_end_eff = min(settlement_date, cf.accrual_end)
            if acc_end_eff <= cf.accrual_start:
                return -(cf.coupon_amount) if cf.is_ex_dividend else 0.0

            if acc_end_eff == cf.accrual_end and dcc.name == "ACT/ACT_ICMA":
                cum_accrued = cf.coupon_amount
            else:
                dcf_acc = dcc.year_fraction(
                    cf.accrual_start,
                    acc_end_eff,
                    ref_start=cf.reference_start,
                    ref_end=cf.reference_end,
                    freq=bond.frequency,
                )
                if dcc.name == "ACT/ACT_ICMA":
                    dcf_full = cf.dcf
                    cum_accrued = cf.coupon_amount * (dcf_acc / dcf_full) if dcf_full > 0.0 else 0.0
                else:
                    cum_accrued = cf.coupon_rate * notional * dcf_acc

            if cf.is_ex_dividend:
                return -(cf.coupon_amount - cum_accrued)
            return cum_accrued

        if bond.amortisation_schedule and cf.principal_amount > 0.0 and redemption_total > 0.0:
            notional = max(
                0.0, notional - bond.face_value * (cf.principal_amount / redemption_total)
            )

    return 0.0


def extract_remaining_cashflows_and_times(
    bond: TermSheet,
    settlement_date: date,
    *,
    schedule: Sequence[CashFlow | FastCashFlow] | None = None,
) -> tuple[list[float], list[float], float]:
    """Return (cumulative_years_t_k, cashflow_amounts_cf_k, accrued_interest).

    Sequential compounding times match QuantLib CashFlows::npv:
      t_k = sum_{j=1..k} DCF(prev_date_j, pay_date_j, ref_start_j, ref_end_j)
    starting from prev_date_1 = settlement_date.
    """
    if settlement_date < bond.issue_date or settlement_date > bond.maturity_date:
        raise ValidationError(
            f"settlement_date {settlement_date} outside [{bond.issue_date}, {bond.maturity_date}]"
        )

    if schedule is None:
        fast = _try_fast_regular_schedule(bond, settlement_date)
        if fast is not None:
            return fast
        cfs: Sequence[CashFlow | FastCashFlow] = generate_schedule_fast(
            bond, settlement_date=settlement_date
        )
    else:
        cfs = schedule
    accrued = compute_accrued_interest(bond, settlement_date, schedule=cfs)
    dcc = DAY_COUNT_REGISTRY.get(bond.day_count)
    eff_freq = bond.frequency if bond.frequency > 0 else 1

    times: list[float] = []
    amounts: list[float] = []
    cum_t = 0.0
    prev_d = settlement_date

    for cf in cfs:
        if cf.payment_date <= settlement_date:
            continue
        cpn_part = 0.0 if cf.is_ex_dividend else cf.coupon_amount
        prin_part = cf.principal_amount
        amt = cpn_part + prin_part
        if amt == 0.0 and not cf.is_ex_dividend:
            continue

        if bond.coupon_type != CouponType.ZERO and (
            cf.accrual_start <= prev_d or (cf.accrual_start - prev_d).days <= 14
        ):
            dt_full = dcc.year_fraction(
                cf.accrual_start,
                cf.payment_date,
                ref_start=cf.reference_start,
                ref_end=cf.reference_end,
                freq=eff_freq,
            )
            dt_acc = dcc.year_fraction(
                cf.accrual_start,
                prev_d,
                ref_start=cf.reference_start,
                ref_end=cf.reference_end,
                freq=eff_freq,
            )
            dt = dt_full - dt_acc
        else:
            dt = dcc.year_fraction(
                prev_d,
                cf.payment_date,
                ref_start=cf.reference_start,
                ref_end=cf.reference_end,
                freq=eff_freq,
            )
        cum_t += max(0.0, dt)
        times.append(cum_t)
        amounts.append(amt)
        prev_d = cf.payment_date

    return times, amounts, accrued


def dirty_price_from_times(
    times: list[float],
    amounts: list[float],
    ytm: float,
    frequency: int,
) -> float:
    """Compute dirty price Dirty(y) = sum_k CF_k * (1 + y/f)^(-f * t_k)."""
    eff_freq = float(frequency if frequency > 0 else 1)
    base = 1.0 + ytm / eff_freq
    if base <= 0.0:
        raise ValidationError(f"Yield {ytm} violates domain 1 + y/f > 0 (f={eff_freq})")
    return float(
        sum(
            (amt * (base ** (-eff_freq * t)) for t, amt in zip(times, amounts, strict=True)),
            0.0,
        )
    )


def price_from_yield(
    bond: TermSheet,
    settlement_date: date,
    ytm: float,
    *,
    schedule: list[CashFlow] | None = None,
) -> tuple[float, float, float]:
    """Compute (clean_price, dirty_price, accrued_interest) for a fixed-income bond."""
    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        res = price_tbill(bond, settlement_date, ytm=ytm)
        return res.clean_price, res.dirty_price, res.accrued_interest

    times, amounts, accrued = extract_remaining_cashflows_and_times(
        bond, settlement_date, schedule=schedule
    )
    if not times:
        return 0.0, 0.0, accrued
    dirty = dirty_price_from_times(times, amounts, ytm, bond.frequency)
    clean = dirty - accrued
    return clean, dirty, accrued


def price_bond(
    bond: TermSheet,
    settlement_date: date,
    *,
    ytm: float | None = None,
    clean_price: float | None = None,
    dirty_price: float | None = None,
    curve: Curve | None = None,
    spread_bps: float = 0.0,
    backend: str | None = None,
) -> PricingResult:
    """Full pricing and risk computation from yield, clean_price, dirty_price, or curve."""
    import os

    from bondsmith.pricing.risk import compute_risk_from_times
    from bondsmith.pricing.ytm import solve_ytm_from_times

    if curve is not None and ytm is None and clean_price is None and dirty_price is None:
        from bondsmith.curves.zspread import price_off_curve

        return price_off_curve(bond, settlement_date, curve, spread_bps=spread_bps)

    chosen_backend = backend or os.getenv("BONDSMITH_BACKEND", "").strip() or None
    if chosen_backend is not None and chosen_backend.lower() != "scalar":
        from bondsmith.pricing.backends import resolve_backend

        return resolve_backend(chosen_backend, batch=False).price_single(
            bond,
            settlement_date,
            ytm=ytm,
            clean_price=clean_price,
            dirty_price=dirty_price,
        )

    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        mkt_p = clean_price if clean_price is not None else dirty_price
        return price_tbill(bond, settlement_date, ytm=ytm, price=mkt_p)

    times, amounts, accrued = extract_remaining_cashflows_and_times(bond, settlement_date)
    if not times:
        raise ValidationError(
            f"Bond {bond.bond_id} has no remaining cash flows after {settlement_date}"
        )

    if ytm is not None:
        resolved_y = ytm
        dirty = dirty_price_from_times(times, amounts, resolved_y, bond.frequency)
        clean = dirty - accrued
        quote_source = "yield"
    elif clean_price is not None:
        target_dirty = clean_price + accrued
        ytm_res = solve_ytm_from_times(
            times, amounts, target_dirty, bond.frequency, bond_id=bond.bond_id
        )
        resolved_y = ytm_res.ytm
        dirty = target_dirty
        clean = clean_price
        quote_source = "clean_price"
    elif dirty_price is not None:
        ytm_res = solve_ytm_from_times(
            times, amounts, dirty_price, bond.frequency, bond_id=bond.bond_id
        )
        resolved_y = ytm_res.ytm
        dirty = dirty_price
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
        backend_used="scalar",
        passthrough=dict(bond.passthrough),
    )
