"""Interest-rate and credit-spread scenario shocks and portfolio P&L attribution."""

from bondsmith.scenarios.portfolio import run_scenario
from bondsmith.scenarios.shocks import CurveShock, apply_shock_to_curve, parse_shock_spec

__all__ = [
    "CurveShock",
    "apply_shock_to_curve",
    "parse_shock_spec",
    "run_scenario",
]
