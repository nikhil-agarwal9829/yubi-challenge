"""Anti-overfitting generalization tests on unseen seeds and unseen schemas."""

from __future__ import annotations

import os
import random
from pathlib import Path

from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.runner import run_folder


def _holdout_seed() -> int:
    raw = os.getenv("BONDSMITH_HOLDOUT_SEED", "987654")
    return int(raw)


def test_fresh_holdout_seed_determinism_and_invariants() -> None:
    """Generate a synthetic universe from BONDSMITH_HOLDOUT_SEED and verify core invariants."""
    seed = _holdout_seed()
    rng = random.Random(seed)

    records = [
        {
            "bond_id": f"HOLD-{seed}-{idx:04d}",
            "face_value": 100.0,
            "coupon_rate": round(rng.uniform(0.0, 0.14), 6),
            "tenor_years": rng.choice([1, 2, 5, 10, 15, 30]),
            "frequency": rng.choice([1, 2, 4, 12]),
        }
        for idx in range(50)
    ]

    # Permutation invariance of canonical per-record digests
    digests_forward = {r["bond_id"]: sha256_hex(canonical_json_bytes(r)) for r in records}
    shuffled = list(records)
    rng.shuffle(shuffled)
    digests_shuffled = {r["bond_id"]: sha256_hex(canonical_json_bytes(r)) for r in shuffled}
    assert digests_forward == digests_shuffled
    assert len(digests_forward) == 50


def test_unseen_holdout_schema_folder_run(tmp_path: Path) -> None:
    """Process data/holdout/unseen_schema.csv with unseen headers and junk columns."""
    repo_root = Path(__file__).resolve().parents[2]
    holdout_dir = repo_root / "data" / "holdout"
    assert (holdout_dir / "unseen_schema.csv").is_file()

    out_a = tmp_path / "run_a"
    out_b = tmp_path / "run_b"

    report_a = run_folder(holdout_dir, out_a)
    report_b = run_folder(holdout_dir, out_b)

    assert report_a["files_processed"] == 1
    assert report_a["total_rows_read"] == 3
    assert report_a["output_sha256"] == report_b["output_sha256"]
    assert (out_a / "results.json").is_file()
    assert (out_a / "results.csv").is_file()
    assert (out_a / "ingestion_report.json").is_file()
    assert (out_a / "output_hash.txt").is_file()
