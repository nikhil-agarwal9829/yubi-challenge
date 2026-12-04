"""End-to-end and chunked streaming ingestion pipeline."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from bondsmith.domain.enums import RecordKind
from bondsmith.domain.models import (
    Bid,
    CurvePoint,
    IngestionBundle,
    IngestionReport,
    Quote,
    TermSheet,
)
from bondsmith.ingest.mapper import HeaderMappingResult, map_headers
from bondsmith.ingest.normalise import ColumnScanStats, ColumnUnitDecision
from bondsmith.ingest.readers import compute_file_sha256, iter_raw_chunks, read_headers_preview
from bondsmith.ingest.sniffer import detect_format, detect_record_kind
from bondsmith.ingest.validator import (
    SPREAD_FIELDS,
    UNIT_MANAGED_FIELDS,
    ValidationAccumulator,
    validate_and_build_row,
)


@dataclass(frozen=True)
class IngestedChunk:
    """Single validated chunk emitted by streaming ingestion."""

    term_sheets: list[TermSheet]
    quotes: list[Quote]
    curve_points: list[CurvePoint]
    bids: list[Bid]


@dataclass
class _PipelineContext:
    path: Path
    format_detected: str
    file_sha256: str
    record_kind: RecordKind
    mapping: HeaderMappingResult
    column_units: dict[str, dict[str, Any]]
    acc: ValidationAccumulator

    def build_report(self) -> IngestionReport:
        return IngestionReport(
            source_file=str(self.path),
            file_sha256=self.file_sha256,
            format_detected=self.format_detected,
            record_kind=self.record_kind,
            rows_read=self.acc.rows_read,
            rows_accepted=self.acc.rows_accepted,
            rows_quarantined=self.acc.rows_quarantined,
            column_mapping=self.mapping.column_mapping,
            ignored_fields=self.mapping.ignored_fields,
            suggested_mappings=self.mapping.suggested_mappings,
            column_units=self.column_units,
            conversions=self.acc.conversions,
            defaults_applied=self.acc.defaults_applied,
            row_defaults=self.acc.row_defaults,
            duplicate_bond_ids=self.acc.duplicate_bond_ids,
            warnings=self.acc.warnings,
            quarantined_rows=self.acc.quarantined_rows,
        )


def _scan_columns_streaming(
    file_path: Path,
    *,
    format_detected: str,
    sheet_name: str | None,
    chunk_size: int,
    initial_headers: list[str],
    explicit_kind: RecordKind | str | None,
    rate_unit: Literal["auto", "percent", "decimal", "bps"],
) -> tuple[HeaderMappingResult, RecordKind, dict[str, ColumnUnitDecision]]:
    """Pre-scan file in bounded memory to discover all headers and infer per-column units."""
    seen_headers: list[str] = list(initial_headers)
    seen_header_set: set[str] = set(initial_headers)
    mapping = map_headers(seen_headers)
    stats_by_field: dict[str, ColumnScanStats] = {}

    for raw_chunk in iter_raw_chunks(
        file_path,
        format_detected=format_detected,
        sheet_name=sheet_name,
        chunk_size=chunk_size,
    ):
        new_keys = [
            k
            for _, row in raw_chunk
            for k in row
            if k != "__parse_error__" and k not in seen_header_set
        ]
        if new_keys:
            for k in new_keys:
                if k not in seen_header_set:
                    seen_headers.append(k)
                    seen_header_set.add(k)
            mapping = map_headers(seen_headers)

        unit_raw_cols = {
            raw_h: canon
            for raw_h, canon in mapping.column_mapping.items()
            if canon in UNIT_MANAGED_FIELDS
        }
        if not unit_raw_cols:
            continue

        for canon in unit_raw_cols.values():
            if canon not in stats_by_field:
                stats_by_field[canon] = ColumnScanStats(field_name=canon)

        for _, row in raw_chunk:
            for raw_h, canon in unit_raw_cols.items():
                if raw_h in row:
                    stats_by_field[canon].observe(row[raw_h])

    detected_kind = detect_record_kind(mapping.column_mapping.values(), explicit=explicit_kind)
    decisions = {
        canon: stats.resolve(rate_unit=rate_unit, is_spread=(canon in SPREAD_FIELDS))
        for canon, stats in stats_by_field.items()
    }
    return mapping, detected_kind, decisions


def iter_ingest_chunks(
    path: Path | str,
    *,
    format_hint: str | None = None,
    record_kind: RecordKind | str | None = None,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    dayfirst: bool = True,
    preset: str | None = None,
    sheet_name: str | None = None,
    chunk_size: int = 50_000,
) -> tuple[Iterator[IngestedChunk], _PipelineContext]:
    """Stream validated canonical chunks from large input files in bounded memory."""
    file_path = Path(path)
    fmt = detect_format(file_path, format_hint=format_hint)
    file_sha = compute_file_sha256(file_path)

    raw_headers = read_headers_preview(file_path, format_detected=fmt, sheet_name=sheet_name)
    mapping, detected_kind, column_decisions = _scan_columns_streaming(
        file_path,
        format_detected=fmt,
        sheet_name=sheet_name,
        chunk_size=chunk_size,
        initial_headers=raw_headers,
        explicit_kind=record_kind,
        rate_unit=rate_unit,
    )

    acc = ValidationAccumulator()
    column_units: dict[str, dict[str, Any]] = {}
    for canon, decision in column_decisions.items():
        column_units[canon] = decision.to_report_dict()
        acc.conversions.append(
            {
                "row_number": None,
                "field": canon,
                "detail": f"column_unit={decision.unit} ({decision.evidence})",
            }
        )
        if decision.weak_evidence:
            acc.warnings.append(
                f"Column '{canon}' weak unit evidence: {decision.evidence} "
                f"(pass --rate-unit to override)"
            )

    ctx = _PipelineContext(
        path=file_path,
        format_detected=fmt,
        file_sha256=file_sha,
        record_kind=detected_kind,
        mapping=mapping,
        column_units=column_units,
        acc=acc,
    )

    def _chunk_generator() -> Iterator[IngestedChunk]:
        for raw_chunk in iter_raw_chunks(
            file_path,
            format_detected=fmt,
            sheet_name=sheet_name,
            chunk_size=chunk_size,
        ):
            ts_list: list[TermSheet] = []
            qt_list: list[Quote] = []
            cp_list: list[CurvePoint] = []
            bid_list: list[Bid] = []

            for row_num, raw_row in raw_chunk:
                ts, qt, cp, bid = validate_and_build_row(
                    row_number=row_num,
                    raw_row=raw_row,
                    column_mapping=ctx.mapping.column_mapping,
                    record_kind=ctx.record_kind,
                    rate_unit=rate_unit,
                    dayfirst=dayfirst,
                    explicit_preset=preset,
                    column_decisions=column_decisions,
                    acc=ctx.acc,
                )
                if ts is not None:
                    ts_list.append(ts)
                if qt is not None:
                    qt_list.append(qt)
                if cp is not None:
                    cp_list.append(cp)
                if bid is not None:
                    bid_list.append(bid)

            yield IngestedChunk(
                term_sheets=ts_list,
                quotes=qt_list,
                curve_points=cp_list,
                bids=bid_list,
            )

    return _chunk_generator(), ctx


def ingest_file(
    path: Path | str,
    *,
    format_hint: str | None = None,
    record_kind: RecordKind | str | None = None,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    dayfirst: bool = True,
    preset: str | None = None,
    sheet_name: str | None = None,
    chunk_size: int = 50_000,
) -> IngestionBundle:
    """Ingest a file into canonical Pydantic v2 models and emit an IngestionReport."""
    chunk_iter, ctx = iter_ingest_chunks(
        path,
        format_hint=format_hint,
        record_kind=record_kind,
        rate_unit=rate_unit,
        dayfirst=dayfirst,
        preset=preset,
        sheet_name=sheet_name,
        chunk_size=chunk_size,
    )

    all_ts: list[TermSheet] = []
    all_qt: list[Quote] = []
    all_cp: list[CurvePoint] = []
    all_bid: list[Bid] = []

    for chunk in chunk_iter:
        all_ts.extend(chunk.term_sheets)
        all_qt.extend(chunk.quotes)
        all_cp.extend(chunk.curve_points)
        all_bid.extend(chunk.bids)

    return IngestionBundle(
        term_sheets=all_ts,
        quotes=all_qt,
        curve_points=all_cp,
        bids=all_bid,
        report=ctx.build_report(),
    )
