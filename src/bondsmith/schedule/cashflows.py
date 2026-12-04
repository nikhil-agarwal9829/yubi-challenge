"""Full bond cash-flow schedule generation (coupons, stubs, steps, amortisation, ex-div)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from bondsmith.conventions import (
    BDC_REGISTRY,
    CALENDAR_REGISTRY,
    DAY_COUNT_REGISTRY,
    PRESET_REGISTRY,
)
from bondsmith.domain.enums import CouponType
from bondsmith.domain.models import CashFlow, TermSheet
from bondsmith.schedule.stubs import generate_coupon_periods


def _coupon_rate_for_period(bond: TermSheet, period_start: date) -> float:
    if bond.coupon_type in (CouponType.ZERO, CouponType.TBILL_DISCOUNT):
        return 0.0
    base_rate = float(bond.coupon_rate or 0.0)
    if bond.coupon_type == CouponType.STEP_UP and bond.coupon_steps:
        active = base_rate
        for step in bond.coupon_steps:
            if step.effective_date <= period_start:
                active = step.rate
        return active
    return base_rate


def _principal_for_period(
    bond: TermSheet,
    period_start: date,
    period_end: date,
    is_last: bool,
    remaining_principal: float,
) -> float:
    if bond.amortisation_schedule:
        paid = 0.0
        redemption_total = float(
            bond.redemption_value if bond.redemption_value is not None else bond.face_value
        )
        for a_step in bond.amortisation_schedule:
            if period_start < a_step.date <= period_end:
                paid += redemption_total * a_step.principal_pct
        if is_last and remaining_principal - paid > 1e-9:
            paid += remaining_principal - paid
        return paid

    if is_last:
        return float(
            bond.redemption_value if bond.redemption_value is not None else bond.face_value
        )
    return 0.0


def _is_in_ex_period(
    *,
    settlement_date: date | None,
    coupon_date: date,
    ex_days: int,
) -> bool:
    if settlement_date is None or ex_days <= 0:
        return False
    ex_start = coupon_date - timedelta(days=ex_days)
    return ex_start <= settlement_date < coupon_date


@dataclass(frozen=True, slots=True)
class FastCashFlow:
    """Lightweight immutable cash-flow record bypassing Pydantic validation for hot loops."""

    period_index: int
    accrual_start: date
    accrual_end: date
    payment_date: date
    reference_start: date
    reference_end: date
    dcf: float
    coupon_rate: float
    coupon_amount: float
    principal_amount: float
    total_amount: float
    is_ex_dividend: bool
    is_stub: bool


def generate_schedule_fast(
    bond: TermSheet,
    *,
    settlement_date: date | None = None,
    direction: Literal["backward", "forward"] = "backward",
) -> list[FastCashFlow]:
    """Generate lightweight FastCashFlow tuples identically to generate_schedule."""
    dcc = DAY_COUNT_REGISTRY.get(bond.day_count)
    bdc = BDC_REGISTRY.get(bond.business_day_convention)
    cal = CALENDAR_REGISTRY.get(bond.calendar)

    mat_bdc = bdc
    if bond.preset is not None:
        preset = PRESET_REGISTRY.get(bond.preset)
        if bond.business_day_convention == preset.business_day_convention:
            mat_bdc = BDC_REGISTRY.get(preset.maturity_bdc)

    start_anchor = bond.dated_date if bond.dated_date is not None else bond.issue_date
    periods = generate_coupon_periods(
        start_anchor,
        bond.maturity_date,
        bond.frequency,
        end_of_month=bond.end_of_month,
        direction=direction,
        first_coupon_date=bond.first_coupon_date,
        penultimate_coupon_date=bond.penultimate_coupon_date,
    )

    ex_days = bond.ex_coupon_days
    if ex_days == 0 and bond.record_date_days is not None:
        ex_days = bond.record_date_days

    remaining_notional = bond.face_value
    remaining_redemption = float(
        bond.redemption_value if bond.redemption_value is not None else bond.face_value
    )
    cash_flows: list[FastCashFlow] = []
    n_periods = len(periods)

    for idx, p in enumerate(periods, start=1):
        is_last = idx == n_periods
        pay_bdc = mat_bdc if is_last else bdc
        pay_date = pay_bdc.adjust(p.accrual_end, cal)

        dcf = dcc.year_fraction(
            p.accrual_start,
            p.accrual_end,
            ref_start=p.reference_start,
            ref_end=p.reference_end,
            freq=bond.frequency,
        )
        cpn_rate = _coupon_rate_for_period(bond, p.accrual_start)
        cpn_amt = cpn_rate * remaining_notional * dcf

        principal_amt = _principal_for_period(
            bond,
            p.accrual_start,
            p.accrual_end,
            is_last,
            remaining_redemption,
        )
        if bond.amortisation_schedule and principal_amt > 0.0:
            redemption_total = float(
                bond.redemption_value if bond.redemption_value is not None else bond.face_value
            )
            frac = principal_amt / redemption_total if redemption_total > 0.0 else 0.0
            remaining_notional = max(0.0, remaining_notional - bond.face_value * frac)
            remaining_redemption = max(0.0, remaining_redemption - principal_amt)

        ex_div = _is_in_ex_period(
            settlement_date=settlement_date,
            coupon_date=p.accrual_end,
            ex_days=ex_days,
        )

        cash_flows.append(
            FastCashFlow(
                period_index=idx,
                accrual_start=p.accrual_start,
                accrual_end=p.accrual_end,
                payment_date=pay_date,
                reference_start=p.reference_start,
                reference_end=p.reference_end,
                dcf=dcf,
                coupon_rate=cpn_rate,
                coupon_amount=cpn_amt,
                principal_amount=principal_amt,
                total_amount=cpn_amt + principal_amt,
                is_ex_dividend=ex_div,
                is_stub=p.is_stub,
            )
        )

    return cash_flows


def generate_schedule(
    bond: TermSheet,
    *,
    settlement_date: date | None = None,
    direction: Literal["backward", "forward"] = "backward",
) -> list[CashFlow]:
    """Generate canonical CashFlow list for a TermSheet.

    Accrual dates remain unadjusted; payment dates are adjusted by the
    registered business-day convention and holiday calendar (with optional
    preset maturity_bdc for Indian G-Sec/SEBI corporate maturity Preceding rule).
    """
    return [
        CashFlow(
            period_index=cf.period_index,
            accrual_start=cf.accrual_start,
            accrual_end=cf.accrual_end,
            payment_date=cf.payment_date,
            reference_start=cf.reference_start,
            reference_end=cf.reference_end,
            dcf=cf.dcf,
            coupon_rate=cf.coupon_rate,
            coupon_amount=cf.coupon_amount,
            principal_amount=cf.principal_amount,
            total_amount=cf.total_amount,
            is_ex_dividend=cf.is_ex_dividend,
            is_stub=cf.is_stub,
        )
        for cf in generate_schedule_fast(bond, settlement_date=settlement_date, direction=direction)
    ]
