"""End-to-end and chunked streaming ingestion pipeline."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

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
from bondsmith.ingest.readers import compute_file_sha256, iter_raw_chunks, read_headers_preview
from bondsmith.ingest.sniffer import detect_format, detect_record_kind
from bondsmith.ingest.validator import ValidationAccumulator, validate_and_build_row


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
            conversions=self.acc.conversions,
            defaults_applied=self.acc.defaults_applied,
            row_defaults=self.acc.row_defaults,
            duplicate_bond_ids=self.acc.duplicate_bond_ids,
            warnings=self.acc.warnings,
            quarantined_rows=self.acc.quarantined_rows,
        )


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
    mapping = map_headers(raw_headers)
    detected_kind = detect_record_kind(mapping.column_mapping.values(), explicit=record_kind)

    ctx = _PipelineContext(
        path=file_path,
        format_detected=fmt,
        file_sha256=file_sha,
        record_kind=detected_kind,
        mapping=mapping,
        acc=ValidationAccumulator(),
    )

    def _chunk_generator() -> Iterator[IngestedChunk]:
        for raw_chunk in iter_raw_chunks(
            file_path,
            format_detected=fmt,
            sheet_name=sheet_name,
            chunk_size=chunk_size,
        ):
            # Re-check headers in case JSON/JSONL/YAML rows add keys across records
            chunk_keys = list(
                dict.fromkeys(k for _, r in raw_chunk for k in r if k != "__parse_error__")
            )
            if set(chunk_keys) - set(ctx.mapping.column_mapping) - set(ctx.mapping.ignored_fields):
                all_keys = list(
                    dict.fromkeys(
                        list(ctx.mapping.column_mapping.keys())
                        + ctx.mapping.ignored_fields
                        + chunk_keys
                    )
                )
                ctx.mapping = map_headers(all_keys)
                if record_kind is None:
                    ctx.record_kind = detect_record_kind(ctx.mapping.column_mapping.values())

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
