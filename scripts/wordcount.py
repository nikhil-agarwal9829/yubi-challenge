#!/usr/bin/env python3
"""Word-count checker for SUBMISSION.md (total and per-section counts)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_SECTION_RE = re.compile(r"^##\s+\d+\..*$")


def count_words_by_section(text: str) -> tuple[int, list[tuple[str, int]]]:
    """Return total whitespace-delimited words and per-section word counts."""
    lines = text.splitlines()
    sections: list[tuple[str, list[str]]] = []
    current_name = "Header"
    current_lines: list[str] = []

    for line in lines:
        if _SECTION_RE.match(line.strip()):
            sections.append((current_name, current_lines))
            current_name = line.strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    sections.append((current_name, current_lines))

    breakdown: list[tuple[str, int]] = []
    total = 0
    for name, sec_lines in sections:
        words = " ".join(sec_lines).split()
        cnt = len(words)
        breakdown.append((name, cnt))
        total += cnt
    return total, breakdown


def main(argv: list[str] | None = None) -> int:
    """CLI entry point enforcing optional word limit."""
    parser = argparse.ArgumentParser(description="Count total and per-section words.")
    parser.add_argument("path", type=Path, help="Markdown file to count")
    parser.add_argument("--limit", type=int, default=800, help="Word limit (default: 800)")
    args = parser.parse_args(argv)

    text = args.path.read_text(encoding="utf-8")
    total, breakdown = count_words_by_section(text)
    for name, cnt in breakdown:
        print(f"  {cnt:4d}  {name}")
    print(f"TOTAL: {total} words (limit {args.limit})")
    if args.limit > 0 and total > args.limit:
        print(f"ERROR: exceeds limit by {total - args.limit} words", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
