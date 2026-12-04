"""Schema-tolerant ingestion layer for Bondsmith."""

from bondsmith.ingest.mapper import HeaderMappingResult, load_aliases, map_headers
from bondsmith.ingest.normalise import (
    ColumnScanStats,
    ColumnUnitDecision,
    normalise_bdc,
    normalise_boolean,
    normalise_coupon_type,
    normalise_date,
    normalise_day_count,
    normalise_frequency,
    normalise_header,
    normalise_number,
    normalise_rate,
    normalise_spread_bps,
    normalise_tenor,
    parse_number_with_meta,
)
from bondsmith.ingest.pipeline import IngestedChunk, ingest_file, iter_ingest_chunks
from bondsmith.ingest.sniffer import detect_format, detect_record_kind, sniff_csv_delimiter

__all__ = [
    "ColumnScanStats",
    "ColumnUnitDecision",
    "HeaderMappingResult",
    "IngestedChunk",
    "detect_format",
    "detect_record_kind",
    "ingest_file",
    "iter_ingest_chunks",
    "load_aliases",
    "map_headers",
    "normalise_bdc",
    "normalise_boolean",
    "normalise_coupon_type",
    "normalise_date",
    "normalise_day_count",
    "normalise_frequency",
    "normalise_header",
    "normalise_number",
    "normalise_rate",
    "normalise_spread_bps",
    "normalise_tenor",
    "parse_number_with_meta",
    "sniff_csv_delimiter",
]
