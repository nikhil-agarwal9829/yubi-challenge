"""High-precision Decimal reference oracle for bond price and accrued interest."""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal, localcontext

from bondsmith.domain.enums import CouponType
from bondsmith.domain.models import CashFlow, TermSheet
from bondsmith.schedule import generate_schedule

_PREC = 50


def _decimal_dcf(
    dcc_name: str,
    start: date,
    end: date,
    *,
    ref_start: date | None = None,
    ref_end: date | None = None,
    freq: int = 2,
) -> Decimal:
    if start == end:
        return Decimal("0")
    if dcc_name in ("30/360_US", "30/360_US_SIA", "30E/360"):
        d1, m1, y1 = start.day, start.month, start.year
        d2, m2, y2 = end.day, end.month, end.year
        if dcc_name == "30/360_US_SIA":
            eom1 = m1 == 2 and d1 == calendar.monthrange(y1, 2)[1]
            eom2 = m2 == 2 and d2 == calendar.monthrange(y2, 2)[1]
            if eom1 and eom2:
                d2 = 30
            if eom1:
                d1 = 30
        if d1 == 31:
            d1 = 30
        if dcc_name == "30E/360":
            if d2 == 31:
                d2 = 30
        elif d2 == 31 and d1 >= 30:
            d2 = 30
        days_30 = 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)
        return Decimal(days_30) / Decimal("360")
    if start > end:
        return -_decimal_dcf(dcc_name, end, start, ref_start=ref_start, ref_end=ref_end, freq=freq)

    if dcc_name == "ACT/365F":
        return Decimal((end - start).days) / Decimal("365")
    if dcc_name == "ACT/360":
        return Decimal((end - start).days) / Decimal("360")
    if dcc_name == "ACT/ACT_ISDA":
        total = Decimal("0")
        cur = start
        for yr in range(start.year, end.year + 1):
            yr_end = date(yr + 1, 1, 1)
            seg_end = end if end < yr_end else yr_end
            if seg_end > cur:
                denom = Decimal("366") if calendar.isleap(yr) else Decimal("365")
                total += Decimal((seg_end - cur).days) / denom
                cur = seg_end
        return total
    if dcc_name == "ACT/365L":
        anchor = ref_end if ref_end is not None else end
        if freq == 1:
            has_feb29 = any(
                calendar.isleap(yr) and start < date(yr, 2, 29) <= anchor
                for yr in range(start.year, anchor.year + 1)
            )
            denom = Decimal("366") if has_feb29 else Decimal("365")
        else:
            denom = Decimal("366") if calendar.isleap(anchor.year) else Decimal("365")
        return Decimal((end - start).days) / denom

    # ACT/ACT_ICMA single-period or reference-period fraction
    r_s = ref_start if ref_start is not None else start
    r_e = ref_end if ref_end is not None else end
    ref_days = (r_e - r_s).days
    if ref_days <= 0:
        return Decimal("0")
    return Decimal((end - start).days) / (Decimal(freq if freq > 0 else 1) * Decimal(ref_days))


def decimal_price_from_yield(
    bond: TermSheet,
    settlement_date: date,
    ytm: Decimal | float | str,
    *,
    schedule: list[CashFlow] | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Compute (clean, dirty, accrued) at 50-digit Decimal precision as verification oracle."""
    with localcontext() as ctx:
        ctx.prec = _PREC
        cfs = (
            schedule
            if schedule is not None
            else generate_schedule(bond, settlement_date=settlement_date)
        )
        y_dec = ytm if isinstance(ytm, Decimal) else Decimal(str(ytm))
        eff_freq = Decimal(bond.frequency if bond.frequency > 0 else 1)
        base = Decimal("1") + (y_dec / eff_freq)
        if base <= Decimal("0"):
            raise ValueError("Decimal oracle domain error: 1 + y/f <= 0")

        # Independent Decimal accrued calculation
        accrued_dec = Decimal("0")
        start_anchor = bond.dated_date if bond.dated_date is not None else bond.issue_date
        if (
            bond.coupon_type not in (CouponType.ZERO, CouponType.TBILL_DISCOUNT)
            and bond.frequency > 0
            and start_anchor < settlement_date < bond.maturity_date
        ):
            notional = Decimal(str(bond.face_value))
            redemp_total = Decimal(
                str(bond.redemption_value if bond.redemption_value is not None else bond.face_value)
            )
            for cf in cfs:
                if cf.payment_date > settlement_date:
                    acc_end_eff = min(settlement_date, cf.accrual_end)
                    if acc_end_eff > cf.accrual_start:
                        dcf_a = _decimal_dcf(
                            bond.day_count,
                            cf.accrual_start,
                            acc_end_eff,
                            ref_start=cf.reference_start,
                            ref_end=cf.reference_end,
                            freq=bond.frequency,
                        )
                        if bond.day_count == "ACT/ACT_ICMA":
                            dcf_full = _decimal_dcf(
                                bond.day_count,
                                cf.accrual_start,
                                cf.accrual_end,
                                ref_start=cf.reference_start,
                                ref_end=cf.reference_end,
                                freq=bond.frequency,
                            )
                            cpn_dec = Decimal(str(cf.coupon_amount))
                            cum = cpn_dec * (dcf_a / dcf_full) if dcf_full > 0 else Decimal("0")
                        else:
                            cum = Decimal(str(cf.coupon_rate)) * notional * dcf_a
                        accrued_dec = (
                            -(Decimal(str(cf.coupon_amount)) - cum) if cf.is_ex_dividend else cum
                        )
                    elif cf.is_ex_dividend:
                        accrued_dec = -Decimal(str(cf.coupon_amount))
                    break
                if bond.amortisation_schedule and cf.principal_amount > 0 and redemp_total > 0:
                    frac = Decimal(str(cf.principal_amount)) / redemp_total
                    notional = max(Decimal("0"), notional - Decimal(str(bond.face_value)) * frac)

        dirty = Decimal("0")
        cum_t = Decimal("0")
        prev_d = settlement_date
        for cf in cfs:
            if cf.payment_date <= settlement_date:
                continue
            cpn_amt = Decimal("0") if cf.is_ex_dividend else Decimal(str(cf.coupon_amount))
            prin_amt = Decimal(str(cf.principal_amount))
            amt = cpn_amt + prin_amt
            if amt == Decimal("0") and not cf.is_ex_dividend:
                continue
            if bond.coupon_type != CouponType.ZERO and (
                cf.accrual_start <= prev_d or (cf.accrual_start - prev_d).days <= 14
            ):
                dt_full = _decimal_dcf(
                    bond.day_count,
                    cf.accrual_start,
                    cf.payment_date,
                    ref_start=cf.reference_start,
                    ref_end=cf.reference_end,
                    freq=int(eff_freq),
                )
                dt_acc = _decimal_dcf(
                    bond.day_count,
                    cf.accrual_start,
                    prev_d,
                    ref_start=cf.reference_start,
                    ref_end=cf.reference_end,
                    freq=int(eff_freq),
                )
                dt = dt_full - dt_acc
            else:
                dt = _decimal_dcf(
                    bond.day_count,
                    prev_d,
                    cf.payment_date,
                    ref_start=cf.reference_start,
                    ref_end=cf.reference_end,
                    freq=int(eff_freq),
                )
            if dt > Decimal("0"):
                cum_t += dt
            dirty += amt * (base ** (-eff_freq * cum_t))
            prev_d = cf.payment_date

        clean = dirty - accrued_dec
        return clean, dirty, accrued_dec
