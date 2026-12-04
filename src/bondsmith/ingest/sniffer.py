"""Format detection, CSV delimiter sniffing, and record-kind classification."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from bondsmith.domain.enums import RecordKind
from bondsmith.domain.errors import IngestionError

SUPPORTED_FORMATS = frozenset({"csv", "tsv", "json", "jsonl", "yaml", "xlsx"})

_EXT_MAP = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".xlsx": "xlsx",
}


def detect_format(path: Path, *, format_hint: str | None = None) -> str:
    """Detect input file format from explicit hint, extension, and magic/content sniffing."""
    if format_hint is not None:
        hint = format_hint.strip().lower().lstrip(".")
        if hint in ("yml",):
            hint = "yaml"
        if hint in ("ndjson",):
            hint = "jsonl"
        if hint not in SUPPORTED_FORMATS:
            raise IngestionError(f"Unsupported format hint: {format_hint!r}")
        return hint

    ext = path.suffix.lower()
    if ext in _EXT_MAP:
        return _EXT_MAP[ext]

    if not path.is_file():
        raise IngestionError(f"Input file does not exist: {path}")

    with path.open("rb") as fh:
        head = fh.read(2048)

    if head.startswith(b"PK\x03\x04"):
        return "xlsx"

    try:
        text = head.decode("utf-8-sig").lstrip()
    except UnicodeDecodeError as exc:
        raise IngestionError(f"Unsupported binary or unreadable file format: {path}") from exc

    if not text:
        raise IngestionError(f"Cannot infer format of empty unknown-extension file: {path}")

    if text.startswith("{") or text.startswith("["):
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if len(lines) > 1 and all(ln.startswith("{") and ln.endswith("}") for ln in lines):
            return "jsonl"
        return "json"

    if "\t" in text.splitlines()[0]:
        return "tsv"
    if any(sep in text.splitlines()[0] for sep in (",", ";", "|")):
        return "csv"
    if ":" in text.splitlines()[0]:
        return "yaml"

    raise IngestionError(f"Unsupported file extension/content: {path}")


def sniff_csv_delimiter(sample_text: str, *, default_delim: str = ",") -> str:
    """Detect delimiter from header line among ',', ';', '|', and '\\t'."""
    first_line = ""
    for line in sample_text.splitlines():
        stripped = line.lstrip("\ufeff").strip()
        if stripped:
            first_line = stripped
            break
    if not first_line:
        return default_delim

    counts = {sep: _count_unquoted(first_line, sep) for sep in (";", "\t", "|", ",")}
    best_sep = max(counts, key=lambda k: (counts[k], k == default_delim))
    return best_sep if counts[best_sep] > 0 else default_delim


def _count_unquoted(line: str, sep: str) -> int:
    in_quotes = False
    count = 0
    for ch in line:
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == sep and not in_quotes:
            count += 1
    return count


def detect_record_kind(
    canonical_fields: Iterable[str],
    *,
    explicit: RecordKind | str | None = None,
) -> RecordKind:
    """Classify canonical record kind from mapped column names."""
    if explicit is not None:
        return RecordKind(explicit)

    fields = set(canonical_fields)

    has_bid = bool(fields & {"investor_id", "bid_price", "bid_yield", "quantity"})
    has_curve = bool(fields & {"tenor", "tenor_years", "par_yield", "zero_rate", "discount_factor"})
    has_term = bool(
        fields
        & {
            "issue_date",
            "maturity_date",
            "coupon_rate",
            "coupon_type",
            "day_count",
            "frequency",
            "face_value",
        }
    )
    has_quote = bool(fields & {"clean_price", "dirty_price", "yield_rate", "spread_bps"})

    if has_bid and not has_curve:
        return RecordKind.BID
    if has_curve and not has_term:
        return RecordKind.CURVE_POINT
    if has_term and has_quote:
        return RecordKind.TERM_SHEET_AND_QUOTE
    if has_quote and not has_term:
        return RecordKind.QUOTE
    return RecordKind.TERM_SHEET
