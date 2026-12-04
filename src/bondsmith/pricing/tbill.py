"""Indian and money-market Treasury Bill pricing & discount-yield math."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import PricingResult, TermSheet


@dataclass(frozen=True)
class TBillMetrics:
    """Computed T-Bill price, true yield, discount yield, and risk metrics."""

    price: float
    true_yield: float
    discount_yield: float
    days_to_maturity: int
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float
    yield_elasticity: float


def tbill_price_from_yield(
    face_value: float,
    true_yield: float,
    days_to_maturity: int,
    *,
    basis: int = 365,
) -> float:
    """Compute T-Bill price from annualized true money-market yield (RBI/FIMMDA ACT/365F).

    Formula: P = FV / (1 + Y * d / 365).
    """
    if days_to_maturity <= 0:
        return face_value
    denom = 1.0 + true_yield * (days_to_maturity / float(basis))
    if denom <= 0.0:
        raise ValidationError(f"Invalid T-Bill yield {true_yield}: 1 + Y*d/{basis} <= 0")
    return face_value / denom


def tbill_yield_from_price(
    face_value: float,
    price: float,
    days_to_maturity: int,
    *,
    basis: int = 365,
) -> tuple[float, float]:
    """Compute (true_yield, bank_discount_yield) from T-Bill price.

    True yield (RBI/CCIL secondary market): Y = ((FV - P) / P) * (365 / d).
    Discount yield (primary): Y_disc = ((FV - P) / FV) * (365 / d).
    """
    if price <= 0.0:
        raise ValidationError(f"T-Bill price must be > 0, got {price}")
    if days_to_maturity <= 0:
        return 0.0, 0.0
    true_y = ((face_value - price) / price) * (float(basis) / days_to_maturity)
    disc_y = ((face_value - price) / face_value) * (float(basis) / days_to_maturity)
    return true_y, disc_y


def price_tbill(
    bond: TermSheet,
    settlement_date: date,
    *,
    ytm: float | None = None,
    price: float | None = None,
) -> PricingResult:
    """Price an Indian/money-market T-Bill (zero accrued, ACT/365F simple yield)."""
    if settlement_date < bond.issue_date or settlement_date > bond.maturity_date:
        raise ValidationError(
            f"settlement_date {settlement_date} outside [{bond.issue_date}, {bond.maturity_date}]"
        )
    days = (bond.maturity_date - settlement_date).days
    basis = 360 if "360" in bond.day_count else 365
    fv = float(bond.redemption_value if bond.redemption_value is not None else bond.face_value)

    if ytm is not None:
        p = tbill_price_from_yield(fv, ytm, days, basis=basis)
        y = ytm
        source = "yield"
    elif price is not None:
        p = price
        y, _ = tbill_yield_from_price(fv, p, days, basis=basis)
        source = "price"
    else:
        raise ValidationError("T-Bill pricing requires either ytm or price")

    t = days / float(basis)
    mac_dur = t
    denom = 1.0 + y * t
    mod_dur = t / denom if denom > 0.0 else 0.0
    convexity = (2.0 * (t**2)) / (denom**2) if denom > 0.0 else 0.0
    dv01 = mod_dur * p * 0.0001
    elasticity = -mod_dur * y

    return PricingResult(
        bond_id=bond.bond_id,
        settlement_date=settlement_date,
        clean_price=p,
        dirty_price=p,
        accrued_interest=0.0,
        ytm=y,
        macaulay_duration=mac_dur,
        modified_duration=mod_dur,
        convexity=convexity,
        dv01=dv01,
        yield_elasticity=elasticity,
        quote_source=source,
        backend_used="scalar",
        passthrough=dict(bond.passthrough),
    )
