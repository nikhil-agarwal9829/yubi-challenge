"""Anti-overfitting generalization tests on unseen seeds and unseen schemas."""

from __future__ import annotations

import os
import random
from datetime import date, timedelta
from pathlib import Path

from bondsmith.domain import CouponType, TermSheet
from bondsmith.ingest import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing import price_bond, solve_ytm
from bondsmith.runner import run_folder


def _holdout_seed() -> int:
    raw = os.getenv("BONDSMITH_HOLDOUT_SEED", "987654")
    return int(raw)


def test_fresh_holdout_seed_determinism_and_invariants() -> None:
    """Generate a synthetic universe from BONDSMITH_HOLDOUT_SEED and verify model invariants."""
    seed = _holdout_seed()
    rng = random.Random(seed)

    base_issue = date(2020, 1, 15)
    bonds: list[TermSheet] = []
    for idx in range(50):
        issue = base_issue + timedelta(days=rng.randint(0, 1000))
        tenor_days = rng.choice([365, 730, 1825, 3650, 5475])
        mat = issue + timedelta(days=tenor_days)
        ctype = rng.choice([CouponType.FIXED, CouponType.ZERO])
        freq = 0 if ctype == CouponType.ZERO else rng.choice([1, 2, 4, 12])
        cpn = 0.0 if ctype == CouponType.ZERO else round(rng.uniform(0.02, 0.14), 6)
        bonds.append(
            TermSheet(
                bond_id=f"HOLD-{seed}-{idx:04d}",
                face_value=100.0,
                issue_date=issue,
                maturity_date=mat,
                coupon_type=ctype,
                coupon_rate=cpn,
                frequency=freq,
            )
        )

    digests_forward = {
        b.bond_id: sha256_hex(canonical_json_bytes(b.model_dump(mode="json"))) for b in bonds
    }
    shuffled = list(bonds)
    rng.shuffle(shuffled)
    digests_shuffled = {
        b.bond_id: sha256_hex(canonical_json_bytes(b.model_dump(mode="json"))) for b in shuffled
    }
    assert digests_forward == digests_shuffled
    assert len(digests_forward) == 50

    # Phase 3 pricing & YTM round-trip invariants on unseen holdout seed universe
    day_counts = [
        "ACT/365F",
        "ACT/360",
        "30/360_US",
        "30/360_US_SIA",
        "30E/360",
        "ACT/ACT_ICMA",
        "ACT/ACT_ISDA",
    ]
    for idx, b in enumerate(bonds[:20]):
        dcc = day_counts[idx % len(day_counts)]
        b_conv = b.model_copy(update={"day_count": dcc})
        settle = b_conv.issue_date + timedelta(days=90)
        y_true = round(rng.uniform(0.01, 0.15), 6)
        res = price_bond(b_conv, settle, ytm=y_true)
        assert res.dirty_price > 0.0
        assert res.accrued_interest >= 0.0
        assert res.modified_duration >= 0.0
        assert res.dv01 >= 0.0
        solved = solve_ytm(b_conv, settle, clean_price=res.clean_price, tol=1e-12)
        assert abs(solved.ytm - y_true) < 1e-9
        res_hi = price_bond(b_conv, settle, ytm=y_true + 0.005)
        assert res_hi.dirty_price < res.dirty_price


def test_unseen_holdout_schema_folder_run(tmp_path: Path) -> None:
    """Process data/holdout/unseen_schema.csv through real ingestion without crashing."""
    repo_root = Path(__file__).resolve().parents[2]
    holdout_csv = repo_root / "data" / "holdout" / "unseen_schema.csv"
    assert holdout_csv.is_file()

    # Ingest directly: unseen column names are ignored cleanly, never guessed/auto-applied
    bundle = ingest_file(holdout_csv)
    assert bundle.report.rows_read == 3
    assert len(bundle.report.ignored_fields) == 12
    assert bundle.report.rows_quarantined == 3

    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"

    report_a = run_folder(holdout_csv.parent, out_a)
    report_b = run_folder(holdout_csv.parent, out_b)

    assert report_a["files_processed"] == 1
    assert report_a["total_rows_read"] == 3
    assert report_a["output_sha256"] == report_b["output_sha256"]
    assert (out_a / "results.json").is_file()
    assert (out_a / "results.csv").is_file()
    assert (out_a / "ingestion_report.json").is_file()
    assert (out_a / "output_hash.txt").is_file()
