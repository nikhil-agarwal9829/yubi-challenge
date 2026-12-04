"""Primary-issuance bond auction clearing (uniform-price & discriminatory) and analysis."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal

import numpy as np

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
from bondsmith.domain.enums import AuctionMode
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import AllocationRow, Bid, DemandResult, TermSheet
from bondsmith.pricing import solve_ytm


def _clear_auction(
    sorted_bids: Sequence[NormalizedBid],
    issue_size: float,
    mode: AuctionMode,
) -> tuple[float, float | None, list[AllocationRow]]:
    """Allocate `issue_size` across bids sorted descending by price, pro-rata at cutoff."""
    # Find cutoff marginal price P_clear where cumulative quantity >= issue_size
    cum = 0.0
    cutoff_price = sorted_bids[-1].price
    cutoff_yield = sorted_bids[-1].yield_rate
    for b in sorted_bids:
        cum += b.quantity
        if cum >= issue_size - 1e-12:
            cutoff_price = b.price
            cutoff_yield = b.yield_rate
            break

    # Partition into strictly infra-marginal (price > cutoff + tol) and marginal (== cutoff)
    tol = 1e-8
    infra: list[NormalizedBid] = []
    marginal: list[NormalizedBid] = []
    for b in sorted_bids:
        if b.price > cutoff_price + tol:
            infra.append(b)
        elif abs(b.price - cutoff_price) <= tol:
            marginal.append(b)

    infra_qty = sum(b.quantity for b in infra)
    remaining = max(0.0, issue_size - infra_qty)
    marginal_qty = sum(b.quantity for b in marginal)
    pro_rata = min(1.0, remaining / marginal_qty) if marginal_qty > 0.0 else 0.0

    allocations: list[AllocationRow] = []
    for b in infra:
        pay_px = cutoff_price if mode == AuctionMode.UNIFORM else b.price
        pay_yld = cutoff_yield if mode == AuctionMode.UNIFORM else b.yield_rate
        allocations.append(
            AllocationRow(
                investor_id=b.investor_id,
                bid_quantity=b.quantity,
                allocated_quantity=b.quantity,
                clearing_price=pay_px,
                clearing_yield=pay_yld,
            )
        )

    running_marg = 0.0
    for idx, b in enumerate(marginal):
        if idx == len(marginal) - 1:
            alloc_qty = max(0.0, remaining - running_marg)
        else:
            alloc_qty = round(b.quantity * pro_rata, 10)
            running_marg += alloc_qty
        pay_px = cutoff_price if mode == AuctionMode.UNIFORM else b.price
        pay_yld = cutoff_yield if mode == AuctionMode.UNIFORM else b.yield_rate
        allocations.append(
            AllocationRow(
                investor_id=b.investor_id,
                bid_quantity=b.quantity,
                allocated_quantity=alloc_qty,
                clearing_price=pay_px,
                clearing_yield=pay_yld,
            )
        )

    return cutoff_price, cutoff_yield, allocations


def _bid_yield_dispersion_bps(norm: Sequence[NormalizedBid]) -> tuple[float | None, float | None]:
    """Compute cross-bidder yield SD (ddof=1) and IQR in basis points."""
    yields = [b.yield_rate for b in norm if b.yield_rate is not None]
    if len(yields) < 2:
        return None, None
    arr = np.asarray(yields, dtype=np.float64) * 1e4
    sd_bps = float(np.std(arr, ddof=1))
    iqr_bps = float(np.percentile(arr, 75) - np.percentile(arr, 25))
    return sd_bps, iqr_bps


def analyze_demand(
    bids: Sequence[Bid],
    issue_size: float,
    *,
    bond: TermSheet | None = None,
    settlement_date: date | None = None,
    mode: Literal["uniform", "discriminatory"] = "uniform",
    window_bps: float = 10.0,
) -> DemandResult:
    """Compute aggregate demand curve, elasticity, and auction clearing allocation."""
    if issue_size <= 0.0:
        raise ValidationError(f"issue_size must be > 0, got {issue_size}")
    if window_bps <= 0.0:
        raise ValidationError(f"window_bps must be > 0, got {window_bps}")

    auction_mode = AuctionMode(mode)
    if not bids:
        return DemandResult(
            issue_id=bond.bond_id if bond is not None else "ISSUE_1",
            issue_size=issue_size,
            auction_mode=auction_mode,
            total_bid_quantity=0.0,
            bid_to_cover=0.0,
        )

    issue_id = bids[0].issue_id
    ref_bond, ref_settle, ref_warnings = resolve_bidbook_reference(
        bids, bond=bond, settlement_date=settlement_date
    )
    norm = normalize_bids(bids, bond=ref_bond, settlement_date=ref_settle)
    demand_curve = build_demand_curve(norm)

    total_qty = sum(b.quantity for b in norm)
    btc = total_qty / issue_size

    # Sort descending by price, tie-break deterministically by investor_id + original_index
    sorted_desc = sorted(norm, key=lambda b: (-b.price, b.investor_id, b.original_index))

    clearing_price: float | None = None
    clearing_yield: float | None = None
    allocations: list[AllocationRow] = []

    if total_qty >= issue_size - 1e-12:
        clearing_price, clearing_yield, allocations = _clear_auction(
            sorted_desc, issue_size, auction_mode
        )
        if clearing_yield is None and ref_bond is not None:
            settle = ref_settle if ref_settle is not None else ref_bond.issue_date
            clearing_yield = solve_ytm(ref_bond, settle, clean_price=clearing_price).ytm

    # Reference yield for ±window_bps when auction is undersubscribed or price-only with ref_bond
    yields_present = [b.yield_rate for b in norm if b.yield_rate is not None]
    y_ref = clearing_yield
    if y_ref is None and yields_present:
        y_ref = float(np.median(np.asarray(yields_present, dtype=np.float64)))

    arc_el = midpoint_arc_elasticity(
        demand_curve,
        p_ref=clearing_price,
        y_ref=y_ref,
        bond=ref_bond,
        settlement_date=ref_settle,
        window_bps=window_bps,
    )
    pt_el = point_elasticity(demand_curve, target_price=clearing_price)
    price_win = compute_price_window(
        demand_curve,
        p_ref=clearing_price,
        y_ref=y_ref,
        bond=ref_bond,
        settlement_date=ref_settle,
        window_bps=window_bps,
    )
    arc_by_window: dict[str, float | None] = {}
    for w_bp in (5.0, 10.0, 25.0):
        key = f"{int(w_bp)}bp"
        arc_by_window[key] = midpoint_arc_elasticity(
            demand_curve,
            p_ref=clearing_price,
            y_ref=y_ref,
            bond=ref_bond,
            settlement_date=ref_settle,
            window_bps=w_bp,
        )

    dpb: float | None = None
    if ref_bond is not None and ref_settle is not None and y_ref is not None:
        dpb = demand_sensitivity_per_bp(
            demand_curve,
            y_ref=y_ref,
            bond=ref_bond,
            settlement_date=ref_settle,
            window_bps=window_bps,
        )

    sd_bps, iqr_bps = _bid_yield_dispersion_bps(norm)

    return DemandResult(
        issue_id=issue_id,
        issue_size=issue_size,
        auction_mode=auction_mode,
        total_bid_quantity=round(total_qty, 10),
        bid_to_cover=btc,
        clearing_price=clearing_price,
        clearing_yield=clearing_yield,
        arc_elasticity=arc_el,
        point_elasticity=pt_el,
        arc_window_bps=window_bps,
        arc_price_window=price_win,
        arc_elasticity_by_window=arc_by_window,
        demand_per_bp=dpb,
        bid_yield_sd_bps=sd_bps,
        bid_yield_iqr_bps=iqr_bps,
        warnings=ref_warnings,
        demand_curve=demand_curve,
        allocations=allocations,
    )
