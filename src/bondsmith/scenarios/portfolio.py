"""Portfolio scenario analysis comparing full revaluation against duration+convexity P&L."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from bondsmith.curves.zspread import price_off_curve
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import BondScenarioImpact, Curve, ScenarioResult, TermSheet
from bondsmith.scenarios.shocks import CurveShock, apply_shock_to_curve


def run_scenario(
    bonds: Sequence[TermSheet],
    base_curve: Curve,
    shock: CurveShock,
    settlement_date: date,
    *,
    nominals: Sequence[float] | None = None,
    base_spreads_bps: Sequence[float] | None = None,
) -> ScenarioResult:
    """Revalue a bond portfolio under `shock` and compute per-bond Taylor attribution.

    For each bond i with full-revaluation base dirty PV P_0, modified duration D_mod,
    convexity C, and implied yield change delta_y = y_shocked - y_base:
      pnl_full_reval = P_shocked - P_0
      pnl_dur_conv_approx = P_0 * (-D_mod * delta_y + 0.5 * C * delta_y^2)
    which leaves strictly O(delta_y^3) residual error and vanishes identically at 0 bp.
    """
    if not bonds:
        raise ValidationError("run_scenario requires at least one TermSheet")
    if nominals is not None and len(nominals) != len(bonds):
        raise ValidationError("nominals length must match bonds")
    if base_spreads_bps is not None and len(base_spreads_bps) != len(bonds):
        raise ValidationError("base_spreads_bps length must match bonds")

    shocked_curve = apply_shock_to_curve(base_curve, shock)
    total_base = 0.0
    total_shocked = 0.0
    total_full_pnl = 0.0
    total_approx_pnl = 0.0
    impacts: list[BondScenarioImpact] = []

    for idx, bond in enumerate(bonds):
        nom = float(nominals[idx]) if nominals is not None else float(bond.face_value)
        scale = nom / float(bond.face_value)
        s0 = float(base_spreads_bps[idx]) if base_spreads_bps is not None else 0.0
        s1 = s0 + float(shock.spread_widening_bps)

        base_res = price_off_curve(bond, settlement_date, base_curve, spread_bps=s0)
        shock_res = price_off_curve(bond, settlement_date, shocked_curve, spread_bps=s1)

        base_pv = base_res.dirty_price * scale
        shocked_pv = shock_res.dirty_price * scale
        full_pnl = shocked_pv - base_pv

        dy = shock_res.ytm - base_res.ytm
        approx_pnl = base_pv * (
            -base_res.modified_duration * dy + 0.5 * base_res.convexity * (dy * dy)
        )

        total_base += base_pv
        total_shocked += shocked_pv
        total_full_pnl += full_pnl
        total_approx_pnl += approx_pnl
        impacts.append(
            BondScenarioImpact(
                bond_id=bond.bond_id,
                base_pv=base_pv,
                shocked_pv=shocked_pv,
                pnl_full_reval=full_pnl,
                pnl_dur_conv_approx=approx_pnl,
            )
        )

    return ScenarioResult(
        scenario_name=shock.name,
        base_portfolio_pv=total_base,
        shocked_portfolio_pv=total_shocked,
        pnl_full_reval=total_full_pnl,
        pnl_dur_conv_approx=total_approx_pnl,
        approx_error=total_approx_pnl - total_full_pnl,
        bond_impacts=impacts,
    )
