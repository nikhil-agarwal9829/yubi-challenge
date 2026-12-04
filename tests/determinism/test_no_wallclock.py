"""Static determinism guard banning wall-clock calls inside src/."""

from __future__ import annotations

import re
from pathlib import Path

FORBIDDEN_PATTERNS = (
    re.compile(r"\bdate\.today\s*\("),
    re.compile(r"\bdatetime\.now\s*\("),
    re.compile(r"\bdatetime\.utcnow\s*\("),
    re.compile(r"\bdatetime\.today\s*\("),
)


def test_no_wallclock_calls_in_src() -> None:
    """Source code must never depend on wall-clock date.today() / datetime.now()."""
    repo_root = Path(__file__).resolve().parents[2]
    src_dir = repo_root / "src"
    violations: list[str] = []

    for py_file in sorted(src_dir.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for pat in FORBIDDEN_PATTERNS:
                if pat.search(line):
                    rel = py_file.relative_to(repo_root)
                    violations.append(f"{rel}:{line_no}: {line.strip()}")

    assert not violations, "Wall-clock calls found in src/:\n" + "\n".join(violations)
