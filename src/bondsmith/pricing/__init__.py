"""Bond pricing, accrued interest, YTM solver, risk metrics, backends, and Decimal oracle."""

from bondsmith.pricing.backends import (
    BACKEND_REGISTRY,
    BatchPricingResult,
    CashFlowBatch,
    NumbaBackend,
    NumpyBackend,
    PricingBackend,
    ScalarBackend,
    default_batch_backend_name,
    prepare_cashflow_batch,
    price_batch,
    resolve_backend,
)
from bondsmith.pricing.decimal_oracle import decimal_price_from_yield
from bondsmith.pricing.numba_kernels import NUMBA_AVAILABLE, warmup_numba
from bondsmith.pricing.risk import RiskMetrics, compute_risk, compute_risk_from_times
from bondsmith.pricing.scalar import (
    compute_accrued_interest,
    dirty_price_from_times,
    extract_remaining_cashflows_and_times,
    price_bond,
    price_from_yield,
)
from bondsmith.pricing.schedule_cache import (
    SCHEDULE_CACHE,
    ScheduleCache,
    get_cached_cashflow_times,
    term_sheet_pricing_key,
)
from bondsmith.pricing.tbill import price_tbill, tbill_price_from_yield, tbill_yield_from_price
from bondsmith.pricing.ytm import YTMResult, solve_ytm, solve_ytm_from_times

__all__ = [
    "BACKEND_REGISTRY",
    "NUMBA_AVAILABLE",
    "SCHEDULE_CACHE",
    "BatchPricingResult",
    "CashFlowBatch",
    "NumbaBackend",
    "NumpyBackend",
    "PricingBackend",
    "RiskMetrics",
    "ScalarBackend",
    "ScheduleCache",
    "YTMResult",
    "compute_accrued_interest",
    "compute_risk",
    "compute_risk_from_times",
    "decimal_price_from_yield",
    "default_batch_backend_name",
    "dirty_price_from_times",
    "extract_remaining_cashflows_and_times",
    "get_cached_cashflow_times",
    "prepare_cashflow_batch",
    "price_batch",
    "price_bond",
    "price_from_yield",
    "price_tbill",
    "resolve_backend",
    "solve_ytm",
    "solve_ytm_from_times",
    "tbill_price_from_yield",
    "tbill_yield_from_price",
    "term_sheet_pricing_key",
    "warmup_numba",
]
