"""Unit, invariant, Hypothesis property, and CLI tests for demand elasticity and auctions."""

from __future__ import annotations

import os
import random
from datetime import date
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.demand import analyze_demand
from bondsmith.domain import AuctionMode, Bid, TermSheet


def _ref_bond() -> TermSheet:
    return TermSheet(
        bond_id="GOI_2036_730",
        preset="IN_GSEC",
        issue_date=date(2026, 6, 15),
        maturity_date=date(2036, 6, 15),
        coupon_rate=0.073,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Following",
        calendar="IN_NSE",
    )


def test_demand_clearing_pro_rata_elasticity_and_revenue_ordering() -> None:
    """Verify pro-rata marginal tie allocation, exact sum, elasticity < 0, and revenue order."""
    bond = _ref_bond()
    settle = date(2026, 12, 4)
    bids = [
        Bid(issue_id=bond.bond_id, investor_id="INV_A", bid_price=101.00, quantity=400.0),
        Bid(issue_id=bond.bond_id, investor_id="INV_B", bid_price=100.50, quantity=500.0),
        Bid(issue_id=bond.bond_id, investor_id="INV_C", bid_price=100.50, quantity=500.0),
        Bid(issue_id=bond.bond_id, investor_id="INV_D", bid_price=99.80, quantity=600.0),
    ]
    issue_size = 900.0  # 400 infra at 101 + 500 split 250/250 pro-rata at marginal 100.50

    unif = analyze_demand(bids, issue_size, bond=bond, settlement_date=settle, mode="uniform")
    disc = analyze_demand(
        bids, issue_size, bond=bond, settlement_date=settle, mode="discriminatory"
    )

    # Non-increasing cumulative demand as price increases
    for i in range(len(unif.demand_curve) - 1):
        assert unif.demand_curve[i].price < unif.demand_curve[i + 1].price
        assert (
            unif.demand_curve[i].cumulative_quantity >= unif.demand_curve[i + 1].cumulative_quantity
        )

    assert unif.auction_mode == AuctionMode.UNIFORM
    assert unif.clearing_price == pytest.approx(100.50, abs=1e-8)
    assert unif.clearing_yield is not None and unif.clearing_yield > 0.0
    assert unif.bid_to_cover == pytest.approx(2000.0 / 900.0, abs=1e-9)
    assert sum(a.allocated_quantity for a in unif.allocations) == pytest.approx(
        issue_size, abs=1e-9
    )

    alloc_map = {a.investor_id: a.allocated_quantity for a in unif.allocations}
    assert alloc_map["INV_A"] == pytest.approx(400.0)
    assert alloc_map["INV_B"] == pytest.approx(250.0)
    assert alloc_map["INV_C"] == pytest.approx(250.0)
    assert "INV_D" not in alloc_map

    # Both arc and point price elasticity of demand must be strictly negative here
    assert unif.arc_elasticity is not None and unif.arc_elasticity < 0.0
    assert unif.point_elasticity is not None and unif.point_elasticity < 0.0

    # Discriminatory proceeds >= uniform proceeds
    rev_unif = sum(a.allocated_quantity * a.clearing_price for a in unif.allocations)
    rev_disc = sum(a.allocated_quantity * a.clearing_price for a in disc.allocations)
    assert rev_disc >= rev_unif + 1e-6


def test_undersubscribed_auction_does_not_clear() -> None:
    """Clearing exists iff total bid quantity >= issue_size."""
    bids = [
        Bid(investor_id="I1", bid_price=100.2, quantity=300.0),
        Bid(investor_id="I2", bid_price=99.9, quantity=400.0),
    ]
    res = analyze_demand(bids, 1000.0)
    assert res.total_bid_quantity == 700.0
    assert res.bid_to_cover == pytest.approx(0.7)
    assert res.clearing_price is None
    assert res.clearing_yield is None
    assert res.allocations == []


@given(
    price_qty_pairs=st.lists(
        st.tuples(
            st.floats(min_value=85.0, max_value=115.0, allow_nan=False, allow_infinity=False),
            st.floats(min_value=10.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
        ),
        min_size=3,
        max_size=25,
    ),
    cover_ratio=st.floats(min_value=0.4, max_value=2.0, allow_nan=False, allow_infinity=False),
)
def test_random_bidbook_clearing_and_elasticity_invariants(
    price_qty_pairs: list[tuple[float, float]], cover_ratio: float
) -> None:
    """Property check over random bid books for monotonicity, clearing iff, sum, and sign."""
    bids = [
        Bid(investor_id=f"INV_{i}", bid_price=round(p, 4), quantity=round(q, 4))
        for i, (p, q) in enumerate(price_qty_pairs)
    ]
    total_q = sum(b.quantity for b in bids)
    issue_size = max(1.0, total_q * cover_ratio)

    unif = analyze_demand(bids, issue_size, mode="uniform")
    disc = analyze_demand(bids, issue_size, mode="discriminatory")

    # Non-increasing demand wrt price
    for i in range(len(unif.demand_curve) - 1):
        assert (
            unif.demand_curve[i].cumulative_quantity >= unif.demand_curve[i + 1].cumulative_quantity
        )

    if total_q >= issue_size - 1e-12:
        assert unif.clearing_price is not None
        assert sum(a.allocated_quantity for a in unif.allocations) == pytest.approx(
            issue_size, abs=1e-6
        )
        rev_unif = sum(a.allocated_quantity * a.clearing_price for a in unif.allocations)
        rev_disc = sum(a.allocated_quantity * a.clearing_price for a in disc.allocations)
        assert rev_disc + 1e-8 >= rev_unif
    else:
        assert unif.clearing_price is None
        assert unif.allocations == []

    if unif.arc_elasticity is not None:
        assert unif.arc_elasticity <= 1e-12
    if unif.point_elasticity is not None:
        assert unif.point_elasticity <= 1e-12


def test_demand_cli_and_holdout_seed(tmp_path: Path) -> None:
    """CLI `bondsmith demand` and holdout-seeded bid books execute deterministically."""
    repo_root = Path(__file__).resolve().parents[2]
    bid_csv = repo_root / "data" / "sample" / "bidbook.csv"
    ts_yaml = repo_root / "data" / "sample" / "term_sheets" / "01_in_gsec_10y.yaml"
    out_json = tmp_path / "demand_out.json"

    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "demand",
            str(bid_csv),
            "--issue-size",
            "15000",
            "--term-sheet",
            str(ts_yaml),
            "--settle",
            "2026-12-04",
            "--mode",
            "uniform",
            "--out",
            str(out_json),
        ],
    )
    assert res.exit_code == 0
    assert out_json.is_file()
    assert "Clearing Yield" in res.stdout

    seed = int(os.getenv("BONDSMITH_HOLDOUT_SEED", "987654"))
    rng = random.Random(seed)
    hold_bids = [
        Bid(
            investor_id=f"H_{i}",
            bid_yield=round(rng.uniform(0.068, 0.078), 6),
            quantity=round(rng.uniform(50.0, 500.0), 2),
        )
        for i in range(25)
    ]
    h_res = analyze_demand(hold_bids, 2500.0, bond=_ref_bond(), settlement_date=date(2026, 12, 4))
    assert h_res.clearing_price is not None
    assert h_res.arc_elasticity is not None and h_res.arc_elasticity < 0.0
