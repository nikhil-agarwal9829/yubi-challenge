"""Typer CLI entrypoint for Bondsmith."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.runner import run_folder
from bondsmith.version import APP_NAME, __version__

app = typer.Typer(
    name=APP_NAME,
    help="Bondsmith — deterministic, high-throughput bond pricing engine.",
    no_args_is_help=True,
)
console = Console()


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"{APP_NAME} {__version__}")
        raise typer.Exit()


@app.callback()
def root_callback(
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show Bondsmith version and exit.",
        ),
    ] = None,
) -> None:
    """Bondsmith CLI root command."""
    _ = version


@app.command()
def simulate(
    n: Annotated[int, typer.Option("--n", min=1, help="Number of bonds to simulate.")] = 1000,
    seed: Annotated[int, typer.Option("--seed", help="Deterministic random seed.")] = 42,
    out: Annotated[Path, typer.Option("--out", help="Output directory.")] = Path("data/sample"),
) -> None:
    """Placeholder sample-data verification/generation hook (implemented in Phase 4)."""
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"status": "placeholder", "phase": 1, "n": n, "seed": seed}
    manifest_bytes = canonical_json_bytes(manifest)
    manifest_path = out / "manifest_phase1.json"
    manifest_path.write_bytes(manifest_bytes)
    digest_prefix = sha256_hex(manifest_bytes)[:12]
    console.print(
        f"[green]Prepared sample workspace[/green] {manifest_path} (sha256={digest_prefix})"
    )


@app.command()
def demo(
    data_dir: Annotated[
        Path,
        typer.Option("--data-dir", help="Sample data directory."),
    ] = Path("data/sample"),
) -> None:
    """Run deterministic Phase 1 end-to-end smoke demo and print output SHA-256."""
    payload = {
        "engine": APP_NAME,
        "version": __version__,
        "data_dir": str(data_dir),
        "status": "skeleton_ready",
    }
    digest = sha256_hex(canonical_json_bytes(payload))
    table = Table(title="Bondsmith Smoke Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Engine", f"{APP_NAME} {__version__}")
    table.add_row("Data Dir", str(data_dir))
    table.add_row("Output SHA-256", digest)
    console.print(table)


@app.command()
def run(
    input_dir: Annotated[
        Path | None,
        typer.Option("--input", help="Input directory to ingest and price (defaults to sample)."),
    ] = None,
    out_dir: Annotated[
        Path,
        typer.Option("--out", help="Output directory for results, report, and hash."),
    ] = Path("/tmp/bondsmith_out"),
    skip_tests: Annotated[
        bool,
        typer.Option("--skip-tests", help="Skip quick pytest verification during run."),
    ] = False,
) -> None:
    """End-to-end deterministic run on data/sample (plus tests/bench) or custom --input folder."""
    target_dir = input_dir if input_dir is not None else Path("data/sample")
    if not target_dir.is_dir():
        console.print(f"[red]Input directory not found:[/red] {target_dir}")
        raise typer.Exit(code=1)

    report = run_folder(target_dir, out_dir)

    if input_dir is None:
        if not skip_tests:
            env = dict(os.environ)
            env.setdefault("BONDSMITH_TEST_PROFILE", "quick")
            proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], env=env, check=False)
            if proc.returncode != 0:
                raise typer.Exit(code=proc.returncode)
        bench(quick=True)

    table = Table(title="Bondsmith Run Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Engine", f"{APP_NAME} {__version__}")
    table.add_row("Input Dir", str(target_dir))
    table.add_row("Output Dir", str(out_dir))
    table.add_row("Files Processed", str(report["files_processed"]))
    table.add_row("Total Rows Read", str(report["total_rows_read"]))
    table.add_row("Output SHA-256", str(report["output_sha256"]))
    console.print(table)


@app.command()
def bench(
    quick: Annotated[bool, typer.Option("--quick", help="Run quick benchmark subset.")] = False,
) -> None:
    """Placeholder benchmark hook (implemented in Phase 7)."""
    mode = "quick" if quick else "full"
    console.print(f"[cyan]Benchmark ({mode})[/cyan]: Phase 1 skeleton verified.")


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind host.")] = "0.0.0.0",
    port: Annotated[int, typer.Option("--port", min=1, max=65535, help="Bind port.")] = 8000,
) -> None:
    """Start the FastAPI + static Web UI server."""
    import uvicorn

    uvicorn.run("bondsmith.api.app:app", host=host, port=port, reload=False)


def main() -> None:
    """CLI console script entrypoint."""
    app()


if __name__ == "__main__":
    main()
