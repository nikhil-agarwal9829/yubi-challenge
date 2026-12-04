"""Deterministic serialization and SHA-256 output hashing utilities."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import orjson


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize payload to deterministic, key-sorted JSON bytes."""
    return orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)


def sha256_hex(data: bytes) -> str:
    """Return lowercase hexadecimal SHA-256 digest of data."""
    return hashlib.sha256(data).hexdigest()


def write_lf_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """Write text strictly with LF newlines on every platform."""
    with path.open("w", encoding=encoding, newline="\n") as fh:
        fh.write(content.replace("\r\n", "\n"))
