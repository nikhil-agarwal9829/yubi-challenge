"""Phase 1 smoke tests for package imports and CLI --version."""

from __future__ import annotations

import importlib
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

import bondsmith
from bondsmith.cli import app
from bondsmith.output import canonical_json_bytes, sha256_hex

MODULES = [
    "bondsmith",
    "bondsmith.version",
    "bondsmith.output",
    "bondsmith.cli",
    "bondsmith.domain",
    "bondsmith.ingest",
    "bondsmith.conventions",
    "bondsmith.schedule",
    "bondsmith.pricing",
    "bondsmith.curves",
    "bondsmith.demand",
    "bondsmith.scenarios",
    "bondsmith.sim",
    "bondsmith.api",
    "bondsmith.api.app",
]


@pytest.mark.parametrize("module_name", MODULES)
def test_module_importable(module_name: str) -> None:
    """Every planned package module is importable."""
    mod = importlib.import_module(module_name)
    assert mod is not None


def test_cli_version_flag() -> None:
    """`bondsmith --version` exits 0 and prints package version."""
    proc = subprocess.run(
        [sys.executable, "-m", "bondsmith.cli", "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert bondsmith.__version__ in proc.stdout


def test_output_hash_deterministic() -> None:
    """Canonical JSON serialization and SHA-256 hashing are deterministic."""
    a = sha256_hex(canonical_json_bytes({"b": 2, "a": 1}))
    b = sha256_hex(canonical_json_bytes({"a": 1, "b": 2}))
    assert a == b
    assert len(a) == 64


def test_cli_subcommands_smoke(tmp_path: Path) -> None:
    """CLI --version, simulate, demo, and bench --quick execute cleanly."""
    runner = CliRunner()

    ver_res = runner.invoke(app, ["--version"])
    assert ver_res.exit_code == 0
    assert bondsmith.__version__ in ver_res.stdout

    sim_res = runner.invoke(app, ["simulate", "--n", "10", "--seed", "7", "--out", str(tmp_path)])
    assert sim_res.exit_code == 0
    assert (tmp_path / "universe_1k.csv").exists()
    assert (tmp_path / "quotes.csv").exists()
    assert (tmp_path / "curve_par.csv").exists()
    assert (tmp_path / "bidbook.csv").exists()
    assert (tmp_path / "messy" / "manifest.json").exists()

    demo_res = runner.invoke(app, ["demo", "--data-dir", str(tmp_path)])
    assert demo_res.exit_code == 0
    assert "Output SHA-256" in demo_res.stdout

    bench_res = runner.invoke(app, ["bench", "--help"])
    assert bench_res.exit_code == 0
    assert "quick" in bench_res.stdout

    out_dir = tmp_path / "run_out"
    run_res = runner.invoke(app, ["run", "--input", str(tmp_path), "--out", str(out_dir)])
    assert run_res.exit_code == 0
    assert (out_dir / "results.json").is_file()
    assert (out_dir / "results.csv").is_file()
    assert (out_dir / "ingestion_report.json").is_file()
    assert (out_dir / "output_hash.txt").is_file()

    sample_out = tmp_path / "sample_out"
    sample_res = runner.invoke(
        app,
        [
            "run",
            "--input",
            str(tmp_path),
            "--default-yield",
            "0.07",
            "--skip-tests",
            "--skip-bench",
            "--out",
            str(sample_out),
        ],
    )
    assert sample_res.exit_code == 0
    assert (sample_out / "output_hash.txt").is_file()
