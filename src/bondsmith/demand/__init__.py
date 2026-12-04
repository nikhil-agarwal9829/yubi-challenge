"""Primary-issue demand curve, price elasticity of demand, and auction clearing engine."""

from bondsmith.demand.auction import analyze_demand
from bondsmith.demand.bidbook import (
    NormalizedBid,
    build_demand_curve,
    normalize_bids,
    resolve_bidbook_reference,
)
from bondsmith.demand.elasticity import (
    compute_price_window,
    demand_sensitivity_per_bp,
    midpoint_arc_elasticity,
    point_elasticity,
)

__all__ = [
    "NormalizedBid",
    "analyze_demand",
    "build_demand_curve",
    "compute_price_window",
    "demand_sensitivity_per_bp",
    "midpoint_arc_elasticity",
    "normalize_bids",
    "point_elasticity",
    "resolve_bidbook_reference",
]
