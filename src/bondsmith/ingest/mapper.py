"""Header-to-canonical-schema alias mapper and deterministic fuzzy suggester."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from rapidfuzz import fuzz, process

from bondsmith.ingest.normalise import normalise_header

ALIASES_PATH = Path(__file__).resolve().parent / "aliases.yaml"


@dataclass(frozen=True)
class HeaderMappingResult:
    """Result of mapping raw input headers onto canonical schema field names."""

    column_mapping: dict[str, str]
    ignored_fields: list[str]
    suggested_mappings: dict[str, tuple[str, float]]


@lru_cache(maxsize=1)
def load_aliases() -> tuple[dict[str, str], tuple[str, ...]]:
    """Load aliases.yaml into (normalised_alias -> canonical_field, canonical_choices)."""
    raw_data: Any = yaml.safe_load(ALIASES_PATH.read_text(encoding="utf-8"))
    aliases_section: dict[str, list[str]] = raw_data.get("aliases", {})

    lookup: dict[str, str] = {}
    canonical_fields: list[str] = []
    for canonical, alias_list in aliases_section.items():
        canonical_str = str(canonical)
        canonical_fields.append(canonical_str)
        lookup[normalise_header(canonical_str)] = canonical_str
        for alias in alias_list:
            norm_alias = normalise_header(str(alias))
            if norm_alias and norm_alias not in lookup:
                lookup[norm_alias] = canonical_str

    return lookup, tuple(sorted(canonical_fields))


def map_headers(
    raw_headers: Iterable[str],
    *,
    suggestion_cutoff: float = 70.0,
) -> HeaderMappingResult:
    """Map raw headers via exact normalised alias match and suggest fuzzy matches only."""
    lookup, canonical_choices = load_aliases()

    column_mapping: dict[str, str] = {}
    ignored_fields: list[str] = []
    suggested_mappings: dict[str, tuple[str, float]] = {}

    seen_targets: set[str] = set()
    for raw_header in raw_headers:
        if raw_header == "__extra_columns__":
            ignored_fields.append(raw_header)
            continue

        norm = normalise_header(raw_header)
        if norm in lookup:
            target = lookup[norm]
            if target not in seen_targets:
                column_mapping[raw_header] = target
                seen_targets.add(target)
                continue

        ignored_fields.append(raw_header)
        if norm:
            match = process.extractOne(
                norm,
                canonical_choices,
                scorer=fuzz.WRatio,
                score_cutoff=suggestion_cutoff,
            )
            if match is not None:
                best_field, score, _ = match
                suggested_mappings[raw_header] = (str(best_field), round(float(score), 2))

    return HeaderMappingResult(
        column_mapping=column_mapping,
        ignored_fields=ignored_fields,
        suggested_mappings=suggested_mappings,
    )
