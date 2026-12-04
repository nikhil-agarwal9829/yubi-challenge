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
from bondsmith.demand import analyze_demand, midpoint_arc_elasticity, point_elasticity
from bondsmith.domain import AuctionMode, Bid, DemandPoint, TermSheet
from bondsmith.ingest import ingest_file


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


def test_linear_demand_exact_arc_and_point_elasticity() -> None:
    """Linear demand Q(P) = a - bP recovers exact arc and point elasticity < 1e-6."""
    a, b = 3000.0, 20.0
    prices = [90.0 + 1.0 * i for i in range(21)]  # [90..110], 21 pts (>= 8 triggers PAVA+PCHIP)
    curve = [DemandPoint(price=p, cumulative_quantity=a - b * p) for p in prices]

    p_ref = 100.0
    q_ref = a - b * p_ref
    expected_el = -b * (p_ref / q_ref)  # -20 * (100 / 1000) = -2.0

    arc = midpoint_arc_elasticity(curve, p_ref=p_ref, price_window_pct=0.02)
    pt = point_elasticity(curve, target_price=p_ref)
    assert arc == pytest.approx(expected_el, abs=1e-10)
    assert pt == pytest.approx(expected_el, abs=1e-6)

    # Sparse linear curve (n < 8 direct PCHIP path) also recovers exact slope
    sparse = [
        DemandPoint(price=p, cumulative_quantity=a - b * p)
        for p in (95.0, 98.0, 100.0, 103.0, 105.0)
    ]
    assert point_elasticity(sparse, target_price=p_ref) == pytest.approx(expected_el, abs=1e-6)


def test_sample_bidbook_elasticity_benchmarks_and_dispersion() -> None:
    """Sample bidbook GOI_2036_730 reproduces desk clearing, dispersion, and ±5/10/25bp values."""
    repo_root = Path(__file__).resolve().parents[2]
    bids = ingest_file(repo_root / "data" / "sample" / "bidbook.csv").bids
    ts_path = repo_root / "data" / "sample" / "term_sheets" / "01_in_gsec_10y.yaml"
    bond = ingest_file(ts_path).term_sheets[0]
    assert bond.bond_id == bids[0].issue_id == "GOI_2036_730"

    issue_size = round(0.65 * sum(b.quantity for b in bids), 2)
    res = analyze_demand(bids, issue_size, bond=bond, settlement_date=date(2026, 12, 4))

    assert res.warnings == []
    assert res.clearing_price == pytest.approx(95.3438, abs=0.02)
    assert res.clearing_yield == pytest.approx(0.07984, abs=1e-5)
    assert res.arc_window_bps == 10.0
    assert res.arc_price_window is not None
    assert res.demand_per_bp is not None and 530.0 <= res.demand_per_bp <= 820.0
    assert res.bid_yield_sd_bps == pytest.approx(12.87, abs=0.25)
    assert res.bid_yield_iqr_bps == pytest.approx(17.30, abs=0.25)

    assert res.arc_elasticity_by_window["5bp"] == pytest.approx(-53.7, rel=0.05)
    assert res.arc_elasticity_by_window["10bp"] == pytest.approx(-62.6, rel=0.05)
    assert res.arc_elasticity_by_window["25bp"] == pytest.approx(-52.3, rel=0.05)
    assert res.arc_elasticity == pytest.approx(-62.6, rel=0.05)
    assert res.point_elasticity is not None and -75.0 <= res.point_elasticity <= -45.0


def test_bid_splitting_invariance_and_fallback_warning() -> None:
    """Splitting bids into smaller lots at identical yields leaves elasticity invariant."""
    repo_root = Path(__file__).resolve().parents[2]
    bids = ingest_file(repo_root / "data" / "sample" / "bidbook.csv").bids
    ts_path = repo_root / "data" / "sample" / "term_sheets" / "01_in_gsec_10y.yaml"
    bond = ingest_file(ts_path).term_sheets[0]
    issue_size = round(0.65 * sum(b.quantity for b in bids), 2)

    base = analyze_demand(bids, issue_size, bond=bond, settlement_date=date(2026, 12, 4))

    # Split every bid into 3 lots summing to the exact original quantity
    split_bids: list[Bid] = []
    for b in bids:
        q1 = round(b.quantity * 0.25, 6)
        q2 = round(b.quantity * 0.35, 6)
        q3 = round(b.quantity - q1 - q2, 6)
        for k, qk in enumerate((q1, q2, q3)):
            split_bids.append(
                Bid(
                    issue_id=b.issue_id,
                    investor_id=f"{b.investor_id}_{k}",
                    bid_yield=b.bid_yield,
                    quantity=qk,
                )
            )
    split = analyze_demand(split_bids, issue_size, bond=bond, settlement_date=date(2026, 12, 4))

    assert split.clearing_price == pytest.approx(base.clearing_price or 0.0, abs=1e-10)
    assert split.arc_elasticity == pytest.approx(base.arc_elasticity or 0.0, abs=1e-10)
    assert split.point_elasticity == pytest.approx(base.point_elasticity or 0.0, abs=1e-10)
    assert split.demand_per_bp == pytest.approx(base.demand_per_bp or 0.0, abs=1e-10)

    # Yield bids with bond=None emit explicit synthetic benchmark fallback warning
    no_ts = analyze_demand(bids[:10], 500.0, bond=None)
    assert no_ts.warnings and "synthetic 10Y" in no_ts.warnings[0]
