"""Header-to-canonical-schema alias mapper and deterministic fuzzy suggester."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from rapidfuzz import fuzz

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


def _suggest_canonical(
    norm_header: str,
    lookup: dict[str, str],
    canonical_choices: tuple[str, ...],
) -> tuple[str, float]:
    """Score a normalised header against canonical fields and aliases (suggest-only)."""
    best_field = canonical_choices[0]
    best_score = -1.0

    # Score against every canonical name (weight 1.0) and alias (slight 0.98 tiebreak)
    candidates: list[tuple[str, str, float]] = [(c, c, 1.0) for c in canonical_choices]
    for alias_norm, canon in lookup.items():
        if alias_norm != canon:
            candidates.append((alias_norm, canon, 0.98))

    for term, canonical_target, weight in candidates:
        wratio = float(fuzz.WRatio(norm_header, term))
        token_set = float(fuzz.token_set_ratio(norm_header, term))
        prefix_score = 0.0
        if len(norm_header) >= 3 and (term.startswith(norm_header) or norm_header.startswith(term)):
            shorter = min(len(norm_header), len(term))
            longer = max(len(norm_header), len(term))
            prefix_score = 80.0 + 20.0 * (shorter / longer)
        score = max(wratio, token_set, prefix_score) * weight
        if score > best_score:
            best_score = score
            best_field = canonical_target

    return best_field, round(best_score, 2)


def map_headers(raw_headers: Iterable[str]) -> HeaderMappingResult:
    """Map raw headers via exact normalised alias match; always suggest for ignored headers."""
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
        query = norm if norm else raw_header.strip().lower()
        suggested_field, score = _suggest_canonical(query, lookup, canonical_choices)
        if score >= 75.0:
            suggested_mappings[raw_header] = (suggested_field, score)

    return HeaderMappingResult(
        column_mapping=column_mapping,
        ignored_fields=ignored_fields,
        suggested_mappings=suggested_mappings,
    )
