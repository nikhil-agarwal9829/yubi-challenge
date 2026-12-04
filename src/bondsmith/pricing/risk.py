"""Fixed-income risk sensitivities (duration, convexity, DV01, yield elasticity)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from bondsmith.domain.enums import CouponType
from bondsmith.domain.models import TermSheet
from bondsmith.pricing.scalar import (
    dirty_price_from_times,
    extract_remaining_cashflows_and_times,
)
from bondsmith.pricing.tbill import price_tbill


@dataclass(frozen=True)
class RiskMetrics:
    """Analytic fixed-income interest-rate risk metrics."""

    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float
    yield_elasticity: float


def compute_risk_from_times(
    times: list[float],
    amounts: list[float],
    ytm: float,
    frequency: int,
    *,
    dirty: float | None = None,
) -> RiskMetrics:
    """Compute analytic duration, convexity, DV01, and price elasticity w.r.t. yield.

    Formulas (standard compounding frequency f):
      D_mac = sum(t_k * PV_k) / Dirty
      D_mod = D_mac / (1 + y/f)
      DV01  = D_mod * Dirty * 0.0001
      Conv  = (1 / Dirty) * sum(t_k * (t_k + 1/f) * PV_k) / (1 + y/f)^2
      E_y   = (dP/P) / (dy/y) = -D_mod * y
    """
    eff_freq = float(frequency if frequency > 0 else 1)
    base = 1.0 + ytm / eff_freq
    d_val = dirty if dirty is not None else dirty_price_from_times(times, amounts, ytm, frequency)
    if d_val <= 0.0:
        return RiskMetrics(0.0, 0.0, 0.0, 0.0, 0.0)

    weighted_t = 0.0
    conv_sum = 0.0
    inv_f = 1.0 / eff_freq
    for t, amt in zip(times, amounts, strict=True):
        pv = amt * (base ** (-eff_freq * t))
        weighted_t += t * pv
        conv_sum += t * (t + inv_f) * pv

    mac_dur = weighted_t / d_val
    mod_dur = mac_dur / base
    convexity = (conv_sum / d_val) / (base * base)
    dv01 = mod_dur * d_val * 0.0001
    yield_elasticity = -mod_dur * ytm
    return RiskMetrics(
        macaulay_duration=mac_dur,
        modified_duration=mod_dur,
        convexity=convexity,
        dv01=dv01,
        yield_elasticity=yield_elasticity,
    )


def compute_risk(bond: TermSheet, settlement_date: date, ytm: float) -> RiskMetrics:
    """Compute analytic risk metrics for a TermSheet at settlement_date and ytm."""
    if bond.coupon_type == CouponType.TBILL_DISCOUNT:
        res = price_tbill(bond, settlement_date, ytm=ytm)
        return RiskMetrics(
            macaulay_duration=res.macaulay_duration,
            modified_duration=res.modified_duration,
            convexity=res.convexity,
            dv01=res.dv01,
            yield_elasticity=res.yield_elasticity,
        )

    times, amounts, _ = extract_remaining_cashflows_and_times(bond, settlement_date)
    return compute_risk_from_times(times, amounts, ytm, bond.frequency)
