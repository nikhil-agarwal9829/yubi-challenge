"""Regression tests for container digest and GitHub Action SHA pinning guard."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _load_check_pins() -> ModuleType:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "check_pins.py"
    spec = importlib.util.spec_from_file_location("check_pins", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_repo_pins_valid() -> None:
    """Repository Dockerfile and workflows pass all digest and SHA pinning checks."""
    repo_root = Path(__file__).resolve().parents[2]
    if (
        not (repo_root / "Dockerfile").is_file()
        or not (repo_root / ".github" / "workflows").is_dir()
    ):
        pytest.skip(
            "repo-level pin check runs in CI via scripts/check_pins.py; "
            "not available inside the container"
        )
    mod = _load_check_pins()
    errors = mod.check_repo_pins(repo_root)
    assert errors == []


def test_check_pins_rejects_bad_digest_length(tmp_path: Path) -> None:
    """Guard catches 71-char duplicated digests, missing digests, and # syntax directives."""
    mod = _load_check_pins()

    bad_df = tmp_path / "Dockerfile"
    bad_df.write_text(
        "# syntax=docker/dockerfile:1\n"
        "FROM python:3.11-slim\n"
        "COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:"
        "9a080616fc96583cc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb "
        "/uv /usr/local/bin/\n",
        encoding="utf-8",
    )
    df_errors = mod.check_dockerfile(bad_df)
    assert len(df_errors) == 3

    bad_wf = tmp_path / "ci.yml"
    bad_wf.write_text(
        "steps:\n  - uses: actions/checkout@v4\n",
        encoding="utf-8",
    )
    wf_errors = mod.check_workflow(bad_wf)
    assert len(wf_errors) == 1
