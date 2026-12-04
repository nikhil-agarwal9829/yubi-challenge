"""Bid-book normalization and aggregate downward-sloping demand construction."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from bondsmith.conventions.day_count import add_months
from bondsmith.domain.enums import CouponType
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import Bid, DemandPoint, TermSheet
from bondsmith.pricing import price_bond, solve_ytm


@dataclass(frozen=True)
class NormalizedBid:
    """Bid resolved to both clean price and yield rate for auction clearing."""

    investor_id: str
    issue_id: str
    price: float
    yield_rate: float | None
    quantity: float
    original_index: int


def _fallback_benchmark_bond(as_of_date: date, ref_coupon: float) -> TermSheet:
    """Deterministic 10Y semi-annual par benchmark when no TermSheet is supplied for yield bids."""
    cpn = min(0.5, max(0.0, ref_coupon))
    return TermSheet(
        bond_id="BENCHMARK_10Y",
        face_value=100.0,
        issue_date=as_of_date,
        maturity_date=add_months(as_of_date, 120),
        coupon_type=CouponType.FIXED,
        coupon_rate=cpn,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
    )


def resolve_bidbook_reference(
    bids: Sequence[Bid],
    *,
    bond: TermSheet | None = None,
    settlement_date: date | None = None,
) -> tuple[TermSheet | None, date | None, list[str]]:
    """Resolve pricing reference bond and settlement date, emitting a warning on fallback."""
    if not bids:
        return bond, settlement_date, []

    if bond is not None:
        ref_settle = settlement_date if settlement_date is not None else bond.issue_date
        return bond, ref_settle, []

    has_yield_only = any(b.bid_price is None and b.bid_yield is not None for b in bids)
    if not has_yield_only:
        return None, settlement_date, []

    yields = [float(b.bid_yield) for b in bids if b.bid_yield is not None]
    avg_y = sum(yields) / len(yields) if yields else 0.07
    ref_settle = settlement_date if settlement_date is not None else date(2026, 12, 4)
    fallback_bond = _fallback_benchmark_bond(ref_settle, round(avg_y, 6))
    warning = (
        f"No matching TermSheet supplied for yield bids on issue {bids[0].issue_id!r}; "
        f"falling back to synthetic 10Y semi-annual par benchmark "
        f"(settle={ref_settle.isoformat()}, coupon={fallback_bond.coupon_rate:.4%})."
    )
    return fallback_bond, ref_settle, [warning]


def normalize_bids(
    bids: Sequence[Bid],
    *,
    bond: TermSheet | None = None,
    settlement_date: date | None = None,
) -> list[NormalizedBid]:
    """Convert heterogeneous price/yield bids into comparable (price, yield_rate) records."""
    if not bids:
        return []

    ref_bond, ref_settle, _ = resolve_bidbook_reference(
        bids, bond=bond, settlement_date=settlement_date
    )

    normalized: list[NormalizedBid] = []
    for idx, bid in enumerate(bids):
        if bid.bid_price is not None:
            px = float(bid.bid_price)
            if bid.bid_yield is not None:
                yld: float | None = float(bid.bid_yield)
            elif ref_bond is not None and ref_settle is not None:
                yld = solve_ytm(ref_bond, ref_settle, clean_price=px).ytm
            else:
                yld = None
        elif bid.bid_yield is not None:
            assert ref_bond is not None and ref_settle is not None
            yld = float(bid.bid_yield)
            px = price_bond(ref_bond, ref_settle, ytm=yld).clean_price
            if px <= 0.0:
                raise ValidationError(f"Converted yield bid {yld} produced non-positive price {px}")
        else:
            raise ValidationError(f"Bid from {bid.investor_id} lacks both bid_price and bid_yield")

        normalized.append(
            NormalizedBid(
                investor_id=bid.investor_id,
                issue_id=bid.issue_id,
                price=px,
                yield_rate=yld,
                quantity=float(bid.quantity),
                original_index=idx,
            )
        )
    return normalized


def build_demand_curve(normalized_bids: Sequence[NormalizedBid]) -> list[DemandPoint]:
    """Aggregate normalized bids into a non-increasing demand schedule Q(P)."""
    if not normalized_bids:
        return []

    # Group by rounded canonical price (1e-8 precision) descending
    by_price: dict[float, tuple[float | None, float]] = {}
    for b in normalized_bids:
        p_key = round(b.price, 8)
        prev_y, prev_q = by_price.get(p_key, (b.yield_rate, 0.0))
        by_price[p_key] = (prev_y if prev_y is not None else b.yield_rate, prev_q + b.quantity)

    sorted_prices = sorted(by_price.keys(), reverse=True)
    cum_q = 0.0
    curve_desc: list[DemandPoint] = []
    for p_key in sorted_prices:
        y_val, qty_at_p = by_price[p_key]
        cum_q += qty_at_p
        curve_desc.append(
            DemandPoint(
                price=p_key,
                yield_rate=y_val,
                cumulative_quantity=round(cum_q, 10),
            )
        )

    # Return ascending by price so Q(P) is visibly non-increasing along increasing P
    return list(reversed(curve_desc))
