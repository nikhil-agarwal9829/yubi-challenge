"""Bond pricing, accrued interest, YTM solver, risk metrics, and Decimal oracle."""

from bondsmith.pricing.decimal_oracle import decimal_price_from_yield
from bondsmith.pricing.risk import RiskMetrics, compute_risk, compute_risk_from_times
from bondsmith.pricing.scalar import (
    compute_accrued_interest,
    dirty_price_from_times,
    extract_remaining_cashflows_and_times,
    price_bond,
    price_from_yield,
)
from bondsmith.pricing.tbill import price_tbill, tbill_price_from_yield, tbill_yield_from_price
from bondsmith.pricing.ytm import YTMResult, solve_ytm, solve_ytm_from_times

__all__ = [
    "RiskMetrics",
    "YTMResult",
    "compute_accrued_interest",
    "compute_risk",
    "compute_risk_from_times",
    "decimal_price_from_yield",
    "dirty_price_from_times",
    "extract_remaining_cashflows_and_times",
    "price_bond",
    "price_from_yield",
    "price_tbill",
    "solve_ytm",
    "solve_ytm_from_times",
    "tbill_price_from_yield",
    "tbill_yield_from_price",
]
