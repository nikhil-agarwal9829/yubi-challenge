"""Streaming and structured format readers for CSV, TSV, JSON, JSONL, YAML, and XLSX."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import openpyxl
import yaml

from bondsmith.domain.errors import IngestionError
from bondsmith.ingest.sniffer import sniff_csv_delimiter

ENVELOPE_KEYS = ("bonds", "quotes", "curve", "curve_points", "bids", "data", "items", "records")


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in 64 KiB streaming chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _extract_records(obj: Any, source: Path) -> list[dict[str, Any]]:
    if obj is None:
        return []
    if isinstance(obj, list):
        out: list[dict[str, Any]] = []
        for idx, item in enumerate(obj, start=1):
            if not isinstance(item, dict):
                raise IngestionError(f"{source}: expected object at item {idx}, got {type(item)}")
            out.append({str(k): v for k, v in item.items()})
        return out
    if isinstance(obj, dict):
        for key in ENVELOPE_KEYS:
            if key in obj and isinstance(obj[key], list):
                return _extract_records(obj[key], source)
        return [{str(k): v for k, v in obj.items()}]
    raise IngestionError(f"{source}: top-level structure must be object or array")


def iter_raw_chunks(
    path: Path,
    *,
    format_detected: str,
    sheet_name: str | None = None,
    chunk_size: int = 50_000,
) -> Iterator[list[tuple[int, dict[str, Any]]]]:
    """Yield (1-based row_number, raw_row_dict) chunks without loading giant CSVs in RAM."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be >= 1")

    if format_detected in ("csv", "tsv"):
        yield from _iter_delimited_chunks(
            path,
            default_delim="\t" if format_detected == "tsv" else ",",
            chunk_size=chunk_size,
        )
        return

    if format_detected == "jsonl":
        yield from _iter_jsonl_chunks(path, chunk_size=chunk_size)
        return

    if format_detected == "json":
        try:
            text = path.read_text(encoding="utf-8-sig")
            if not text.strip():
                return
            obj = json.loads(text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IngestionError(f"Failed to parse JSON file {path}: {exc}") from exc
        records = _extract_records(obj, path)
        for start in range(0, len(records), chunk_size):
            yield [
                (start + i + 1, rec) for i, rec in enumerate(records[start : start + chunk_size])
            ]
        return

    if format_detected == "yaml":
        try:
            text = path.read_text(encoding="utf-8-sig")
            if not text.strip():
                return
            obj = yaml.safe_load(text)
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise IngestionError(f"Failed to parse YAML file {path}: {exc}") from exc
        records = _extract_records(obj, path)
        for start in range(0, len(records), chunk_size):
            yield [
                (start + i + 1, rec) for i, rec in enumerate(records[start : start + chunk_size])
            ]
        return

    if format_detected == "xlsx":
        yield from _iter_xlsx_chunks(path, sheet_name=sheet_name, chunk_size=chunk_size)
        return

    raise IngestionError(f"Unsupported format: {format_detected}")


def _iter_delimited_chunks(
    path: Path,
    *,
    default_delim: str,
    chunk_size: int,
) -> Iterator[list[tuple[int, dict[str, Any]]]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            sample = fh.read(8192)
            if not sample.strip():
                return
            delim = sniff_csv_delimiter(sample, default_delim=default_delim)
            fh.seek(0)
            reader = csv.DictReader(fh, delimiter=delim)
            if reader.fieldnames is None:
                return
            # Ensure clean header keys (preserve raw keys except BOM already stripped by utf-8-sig)
            clean_fieldnames = [h if h is not None else "" for h in reader.fieldnames]
            reader.fieldnames = clean_fieldnames

            chunk: list[tuple[int, dict[str, Any]]] = []
            for row_num, row in enumerate(reader, start=1):
                if None in row:
                    extra_vals = row.pop(None)
                    row["__extra_columns__"] = extra_vals
                if all(v is None or (isinstance(v, str) and not v.strip()) for v in row.values()):
                    continue
                chunk.append((row_num, dict(row)))
                if len(chunk) >= chunk_size:
                    yield chunk
                    chunk = []
            if chunk:
                yield chunk
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise IngestionError(f"Failed to read delimited file {path}: {exc}") from exc


def _iter_jsonl_chunks(
    path: Path,
    *,
    chunk_size: int,
) -> Iterator[list[tuple[int, dict[str, Any]]]]:
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            chunk: list[tuple[int, dict[str, Any]]] = []
            for line_num, raw_line in enumerate(fh, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                    if not isinstance(parsed, dict):
                        chunk.append(
                            (
                                line_num,
                                {
                                    "__raw__": stripped,
                                    "__parse_error__": "JSONL line must be a JSON object",
                                },
                            )
                        )
                    else:
                        chunk.append((line_num, {str(k): v for k, v in parsed.items()}))
                except json.JSONDecodeError as exc:
                    chunk.append(
                        (
                            line_num,
                            {"__raw__": stripped, "__parse_error__": f"invalid JSON: {exc}"},
                        )
                    )
                if len(chunk) >= chunk_size:
                    yield chunk
                    chunk = []
            if chunk:
                yield chunk
    except (OSError, UnicodeDecodeError) as exc:
        raise IngestionError(f"Failed to read JSONL file {path}: {exc}") from exc


def _iter_xlsx_chunks(
    path: Path,
    *,
    sheet_name: str | None,
    chunk_size: int,
) -> Iterator[list[tuple[int, dict[str, Any]]]]:
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise IngestionError(f"Failed to open XLSX workbook {path}: {exc}") from exc

    try:
        ws: Any
        if sheet_name is not None:
            if sheet_name not in wb.sheetnames:
                raise IngestionError(f"Sheet '{sheet_name}' not found in {path}")
            ws = wb[sheet_name]
        else:
            ws = wb.active
        if ws is None:
            return

        row_iter = ws.iter_rows(values_only=True)
        header_row = next(row_iter, None)
        if header_row is None:
            return

        headers = [
            str(col).strip() if col is not None else f"col_{idx}"
            for idx, col in enumerate(header_row)
        ]
        if not any(h for h in headers):
            return

        chunk: list[tuple[int, dict[str, Any]]] = []
        for row_num, values in enumerate(row_iter, start=1):
            if all(v is None or (isinstance(v, str) and not v.strip()) for v in values):
                continue
            row_dict = {
                headers[idx]: values[idx] if idx < len(values) else None
                for idx in range(len(headers))
            }
            chunk.append((row_num, row_dict))
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
        if chunk:
            yield chunk
    finally:
        wb.close()


def read_headers_preview(
    path: Path, *, format_detected: str, sheet_name: str | None = None
) -> list[str]:
    """Read only headers from a file without consuming large datasets."""
    for chunk in iter_raw_chunks(
        path, format_detected=format_detected, sheet_name=sheet_name, chunk_size=1
    ):
        if chunk:
            return list(chunk[0][1].keys())

    # Header-only CSV/TSV/XLSX fallback
    if format_detected in ("csv", "tsv"):
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            sample = fh.read(4096)
            if not sample.strip():
                return []
            delim = sniff_csv_delimiter(
                sample, default_delim="\t" if format_detected == "tsv" else ","
            )
            fh.seek(0)
            reader = csv.reader(io.StringIO(fh.readline()), delimiter=delim)
            first = next(reader, [])
            return [h for h in first if h]
    return []
