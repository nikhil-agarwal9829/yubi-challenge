"""Out-of-sample folder runner using the real schema-tolerant ingestion pipeline."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any, Literal

from bondsmith.ingest.pipeline import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.version import APP_NAME, __version__

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".xlsx"}


def run_folder(
    input_dir: Path,
    out_dir: Path,
    *,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    dayfirst: bool = True,
    preset: str | None = None,
) -> dict[str, Any]:
    """Ingest every supported file in input_dir and emit deterministic outputs to out_dir."""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)

    discovered = sorted(
        (
            p
            for p in input_dir.rglob("*")
            if (
                p.is_file()
                and not p.name.startswith(".")
                and p.suffix.lower() in SUPPORTED_EXTENSIONS
            )
        ),
        key=lambda p: p.relative_to(input_dir).as_posix(),
    )

    file_reports: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    total_rows_read = 0
    total_rows_accepted = 0
    total_rows_quarantined = 0

    for path in discovered:
        rel = path.relative_to(input_dir).as_posix()
        bundle = ingest_file(path, rate_unit=rate_unit, dayfirst=dayfirst, preset=preset)
        rep = bundle.report
        rep_dict = rep.model_dump(mode="json")
        rep_dict["relative_path"] = rel
        file_reports.append(rep_dict)

        total_rows_read += rep.rows_read
        total_rows_accepted += rep.rows_accepted
        total_rows_quarantined += rep.rows_quarantined

        for ts in bundle.term_sheets:
            results.append(
                {
                    "file": rel,
                    "record_kind": rep.record_kind.value,
                    "bond_id": ts.bond_id,
                    "issue_date": ts.issue_date.isoformat(),
                    "maturity_date": ts.maturity_date.isoformat(),
                    "coupon_type": ts.coupon_type.value,
                    "coupon_rate": ts.coupon_rate,
                    "frequency": ts.frequency,
                    "day_count": ts.day_count,
                    "status": "ingested_phase2",
                }
            )
        if not bundle.term_sheets:
            for qt in bundle.quotes:
                results.append(
                    {
                        "file": rel,
                        "record_kind": rep.record_kind.value,
                        "bond_id": qt.bond_id,
                        "issue_date": "",
                        "maturity_date": "",
                        "coupon_type": "",
                        "coupon_rate": qt.yield_rate,
                        "frequency": "",
                        "day_count": "",
                        "status": "ingested_quote_phase2",
                    }
                )
            for cp in bundle.curve_points:
                results.append(
                    {
                        "file": rel,
                        "record_kind": rep.record_kind.value,
                        "bond_id": f"{cp.curve_id}:{cp.tenor_years}",
                        "issue_date": cp.as_of_date.isoformat(),
                        "maturity_date": "",
                        "coupon_type": "curve_point",
                        "coupon_rate": cp.par_yield or cp.zero_rate or cp.discount_factor,
                        "frequency": "",
                        "day_count": "",
                        "status": "ingested_curve_phase2",
                    }
                )
            for bid in bundle.bids:
                results.append(
                    {
                        "file": rel,
                        "record_kind": rep.record_kind.value,
                        "bond_id": f"{bid.issue_id}:{bid.investor_id}",
                        "issue_date": "",
                        "maturity_date": "",
                        "coupon_type": "bid",
                        "coupon_rate": bid.bid_yield or bid.bid_price,
                        "frequency": "",
                        "day_count": "",
                        "status": "ingested_bid_phase2",
                    }
                )

    results_bytes = canonical_json_bytes({"results": results})
    output_hash = sha256_hex(results_bytes)

    aggregate_report: dict[str, Any] = {
        "engine": APP_NAME,
        "version": __version__,
        "input_dir": str(input_dir),
        "files_processed": len(file_reports),
        "total_rows_read": total_rows_read,
        "total_rows_accepted": total_rows_accepted,
        "total_rows_quarantined": total_rows_quarantined,
        "files": file_reports,
        "output_sha256": output_hash,
    }

    (out_dir / "results.json").write_bytes(results_bytes)
    (out_dir / "ingestion_report.json").write_bytes(canonical_json_bytes(aggregate_report))
    (out_dir / "output_hash.txt").write_text(f"{output_hash}\n", encoding="utf-8")

    fieldnames = [
        "file",
        "record_kind",
        "bond_id",
        "issue_date",
        "maturity_date",
        "coupon_type",
        "coupon_rate",
        "frequency",
        "day_count",
        "status",
    ]
    with (out_dir / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    return aggregate_report
