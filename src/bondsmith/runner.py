"""Out-of-sample folder runner and deterministic batch orchestration."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openpyxl
import yaml

from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.version import APP_NAME, __version__

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".xlsx"}


@dataclass(frozen=True)
class FileSummary:
    """Summary of a discovered input file in an evaluation folder."""

    relative_path: str
    format_detected: str
    record_kind: str
    file_sha256: str
    headers: list[str]
    rows_read: int


def _detect_csv_delimiter(sample_text: str, ext: str) -> str:
    if ext == ".tsv":
        return "\t"
    first_line = sample_text.splitlines()[0] if sample_text.splitlines() else ""
    for candidate in (";", "|", "\t", ","):
        if candidate in first_line:
            return candidate
    return ","


def _infer_record_kind(headers: list[str]) -> str:
    norm = {h.strip().lower() for h in headers}
    if any("bid" in h or "investor" in h or "quantity" in h for h in norm):
        return "bid"
    if any("tenor" in h or "zero_rate" in h or "par_yield" in h for h in norm):
        return "curve_point"
    if any("clean" in h or "dirty" in h or "yield" in h for h in norm) and any(
        "matur" in h or "cpn" in h or "coupon" in h or "redemption" in h for h in norm
    ):
        return "term_sheet+quote"
    if any("clean" in h or "dirty" in h or "yield" in h or "spread" in h for h in norm):
        return "quote"
    return "term_sheet"


def _inspect_file(path: Path, root: Path) -> FileSummary:
    raw_bytes = path.read_bytes()
    file_hash = sha256_hex(raw_bytes)
    ext = path.suffix.lower()
    rel = path.relative_to(root).as_posix()

    if ext in {".csv", ".tsv"}:
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        delim = _detect_csv_delimiter(text, ext)
        reader = csv.DictReader(text.splitlines(), delimiter=delim)
        headers = [h for h in (reader.fieldnames or []) if h is not None]
        rows = list(reader)
        fmt = "tsv" if delim == "\t" else "csv"
        return FileSummary(rel, fmt, _infer_record_kind(headers), file_hash, headers, len(rows))

    if ext == ".json":
        obj: Any = json.loads(raw_bytes.decode("utf-8-sig"))
        records = obj if isinstance(obj, list) else obj.get("bonds", [obj])
        headers = sorted({str(k) for r in records if isinstance(r, dict) for k in r})
        return FileSummary(
            rel, "json", _infer_record_kind(headers), file_hash, headers, len(records)
        )

    if ext == ".jsonl":
        lines = [ln for ln in raw_bytes.decode("utf-8-sig").splitlines() if ln.strip()]
        records = [json.loads(ln) for ln in lines]
        headers = sorted({str(k) for r in records if isinstance(r, dict) for k in r})
        return FileSummary(
            rel, "jsonl", _infer_record_kind(headers), file_hash, headers, len(records)
        )

    if ext in {".yaml", ".yml"}:
        obj = yaml.safe_load(raw_bytes.decode("utf-8-sig"))
        records = obj if isinstance(obj, list) else [obj] if isinstance(obj, dict) else []
        headers = sorted({str(k) for r in records if isinstance(r, dict) for k in r})
        return FileSummary(
            rel, "yaml", _infer_record_kind(headers), file_hash, headers, len(records)
        )

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        row_iter = ws.iter_rows(values_only=True) if ws is not None else iter(())
        first = next(row_iter, ())
        headers = [str(c) for c in first if c is not None]
        count = sum(1 for _ in row_iter)
    finally:
        wb.close()
    return FileSummary(rel, "xlsx", _infer_record_kind(headers), file_hash, headers, count)


def run_folder(input_dir: Path, out_dir: Path) -> dict[str, Any]:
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

    summaries = [_inspect_file(path, input_dir) for path in discovered]
    results = [
        {
            "file": s.relative_path,
            "format": s.format_detected,
            "record_kind": s.record_kind,
            "rows_read": s.rows_read,
            "file_sha256": s.file_sha256,
            "status": "inspected_phase1",
        }
        for s in summaries
    ]

    report: dict[str, Any] = {
        "engine": APP_NAME,
        "version": __version__,
        "input_dir": str(input_dir),
        "files_processed": len(summaries),
        "total_rows_read": sum(s.rows_read for s in summaries),
        "files": [
            {
                "relative_path": s.relative_path,
                "format_detected": s.format_detected,
                "record_kind": s.record_kind,
                "file_sha256": s.file_sha256,
                "headers": s.headers,
                "rows_read": s.rows_read,
            }
            for s in summaries
        ],
        "warnings": [],
        "quarantined_rows": [],
    }

    results_bytes = canonical_json_bytes({"results": results})
    output_hash = sha256_hex(results_bytes)
    report["output_sha256"] = output_hash

    (out_dir / "results.json").write_bytes(results_bytes)
    (out_dir / "ingestion_report.json").write_bytes(canonical_json_bytes(report))
    (out_dir / "output_hash.txt").write_text(f"{output_hash}\n", encoding="utf-8")

    with (out_dir / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["file", "format", "record_kind", "rows_read", "file_sha256", "status"],
        )
        writer.writeheader()
        writer.writerows(results)

    return report
