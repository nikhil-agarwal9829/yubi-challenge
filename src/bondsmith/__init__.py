"""Bondsmith — deterministic, high-throughput bond pricing engine."""

from bondsmith.conventions import (
    BDC_REGISTRY,
    CALENDAR_REGISTRY,
    DAY_COUNT_REGISTRY,
    PRESET_REGISTRY,
)
from bondsmith.domain import (
    Bid,
    BondsmithError,
    CashFlow,
    ConventionError,
    ConvergenceError,
    Curve,
    CurvePoint,
    IngestionBundle,
    IngestionError,
    IngestionReport,
    PricingResult,
    QuarantinedRow,
    Quote,
    TermSheet,
    ValidationError,
    ValuationDateError,
    resolve_settlement_date,
)
from bondsmith.ingest import ingest_file
from bondsmith.pricing import (
    RiskMetrics,
    YTMResult,
    compute_accrued_interest,
    compute_risk,
    price_bond,
    price_from_yield,
    solve_ytm,
)
from bondsmith.schedule import generate_schedule
from bondsmith.version import __version__

__all__ = [
    "BDC_REGISTRY",
    "CALENDAR_REGISTRY",
    "DAY_COUNT_REGISTRY",
    "PRESET_REGISTRY",
    "Bid",
    "BondsmithError",
    "CashFlow",
    "ConventionError",
    "ConvergenceError",
    "Curve",
    "CurvePoint",
    "IngestionBundle",
    "IngestionError",
    "IngestionReport",
    "PricingResult",
    "QuarantinedRow",
    "Quote",
    "RiskMetrics",
    "TermSheet",
    "ValidationError",
    "ValuationDateError",
    "YTMResult",
    "__version__",
    "compute_accrued_interest",
    "compute_risk",
    "generate_schedule",
    "ingest_file",
    "price_bond",
    "price_from_yield",
    "resolve_settlement_date",
    "solve_ytm",
]
