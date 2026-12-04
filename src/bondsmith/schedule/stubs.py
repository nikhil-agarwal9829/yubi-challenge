"""Coupon date schedule generation with backward/forward stepping, EOM, and stubs."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Literal

from bondsmith.conventions.day_count import add_months


@dataclass(frozen=True)
class CouponPeriod:
    """Unadjusted accrual period with ICMA notional reference bounds."""

    accrual_start: date
    accrual_end: date
    reference_start: date
    reference_end: date
    is_stub: bool


def _is_eom(d: date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def generate_coupon_periods(
    start_date: date,
    maturity_date: date,
    frequency: int,
    *,
    end_of_month: bool = False,
    direction: Literal["backward", "forward"] = "backward",
    first_coupon_date: date | None = None,
    penultimate_coupon_date: date | None = None,
) -> list[CouponPeriod]:
    """Generate unadjusted coupon accrual periods with short/long stub metadata.

    Follows ICMA / QuantLib backward generation from maturity (default) with
    no day-of-month clamping drift across February or 30-day months.
    """
    if maturity_date <= start_date:
        raise ValueError("maturity_date must be strictly after start_date")

    if frequency == 0:
        return [
            CouponPeriod(
                accrual_start=start_date,
                accrual_end=maturity_date,
                reference_start=start_date,
                reference_end=maturity_date,
                is_stub=False,
            )
        ]

    step_months = 12 // frequency
    # EOM applies only when requested AND the anchor date itself is month-end
    anchor_date = penultimate_coupon_date or maturity_date
    use_eom = end_of_month and _is_eom(anchor_date)

    dates: list[date]
    if direction == "backward":
        dates = _backward_dates(
            start_date=start_date,
            maturity_date=maturity_date,
            step_months=step_months,
            use_eom=use_eom,
            first_coupon_date=first_coupon_date,
            penultimate_coupon_date=penultimate_coupon_date,
        )
    elif direction == "forward":
        dates = _forward_dates(
            start_date=start_date,
            maturity_date=maturity_date,
            step_months=step_months,
            use_eom=end_of_month and _is_eom(first_coupon_date or start_date),
            first_coupon_date=first_coupon_date,
            penultimate_coupon_date=penultimate_coupon_date,
        )
    else:
        raise ValueError(f"Unknown schedule generation direction: {direction!r}")

    periods: list[CouponPeriod] = []
    n_periods = len(dates) - 1
    for idx in range(n_periods):
        p_start = dates[idx]
        p_end = dates[idx + 1]

        ref_start = p_start
        ref_end = p_end
        is_stub = False

        if idx == 0 and (direction == "backward" or first_coupon_date is not None):
            expected_start = add_months(p_end, -step_months, end_of_month=use_eom)
            if expected_start != p_start:
                is_stub = True
                ref_start = expected_start
                ref_end = p_end
        elif idx == n_periods - 1 and (
            direction == "forward" or penultimate_coupon_date is not None
        ):
            expected_end = add_months(p_start, step_months, end_of_month=use_eom)
            if expected_end != p_end:
                is_stub = True
                ref_start = p_start
                ref_end = expected_end

        periods.append(
            CouponPeriod(
                accrual_start=p_start,
                accrual_end=p_end,
                reference_start=ref_start,
                reference_end=ref_end,
                is_stub=is_stub,
            )
        )

    return periods


def _backward_dates(
    *,
    start_date: date,
    maturity_date: date,
    step_months: int,
    use_eom: bool,
    first_coupon_date: date | None,
    penultimate_coupon_date: date | None,
) -> list[date]:
    tail_anchor = penultimate_coupon_date or maturity_date
    stop_floor = first_coupon_date or start_date

    core_dates: list[date] = [tail_anchor]
    k = 1
    while True:
        cand = add_months(tail_anchor, -k * step_months, end_of_month=use_eom)
        if cand <= stop_floor:
            break
        core_dates.append(cand)
        k += 1

    core_dates.reverse()

    if penultimate_coupon_date is not None:
        core_dates.append(maturity_date)

    if first_coupon_date is not None:
        if first_coupon_date < core_dates[0]:
            result = [start_date, first_coupon_date, *core_dates]
        elif first_coupon_date == core_dates[0]:
            result = [start_date, *core_dates]
        else:
            result = [
                start_date,
                first_coupon_date,
                *(d for d in core_dates if d > first_coupon_date),
            ]
    else:
        result = [start_date, *core_dates]

    # Deduplicate while preserving strictly ascending order
    deduped: list[date] = []
    for d in result:
        if not deduped or d > deduped[-1]:
            deduped.append(d)
    return deduped


def _forward_dates(
    *,
    start_date: date,
    maturity_date: date,
    step_months: int,
    use_eom: bool,
    first_coupon_date: date | None,
    penultimate_coupon_date: date | None,
) -> list[date]:
    head_anchor = first_coupon_date or start_date
    cap = penultimate_coupon_date or maturity_date

    dates: list[date] = [start_date]
    if first_coupon_date is not None and first_coupon_date > start_date:
        dates.append(first_coupon_date)

    k = 1
    while True:
        cand = add_months(head_anchor, k * step_months, end_of_month=use_eom)
        if cand >= cap:
            break
        dates.append(cand)
        k += 1

    if penultimate_coupon_date is not None and penultimate_coupon_date > dates[-1]:
        dates.append(penultimate_coupon_date)
    if maturity_date > dates[-1]:
        dates.append(maturity_date)
    return dates
