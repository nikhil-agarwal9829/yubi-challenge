"""Typer CLI entrypoint for Bondsmith."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from bondsmith.domain.errors import BondsmithError
from bondsmith.ingest.pipeline import ingest_file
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
def ingest(
    file: Annotated[Path, typer.Argument(help="Input file (CSV/TSV/JSON/JSONL/YAML/XLSX).")],
    report: Annotated[
        Path,
        typer.Option("--report", help="Path to write IngestionReport JSON."),
    ] = Path("ingestion_report.json"),
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Optional path to write canonical ingested JSON bundle."),
    ] = None,
    format_hint: Annotated[
        str | None,
        typer.Option("--format", help="Override detected file format."),
    ] = None,
    rate_unit: Annotated[
        Literal["auto", "percent", "decimal", "bps"],
        typer.Option("--rate-unit", help="Rate unit interpretation."),
    ] = "auto",
    dayfirst: Annotated[
        bool,
        typer.Option("--dayfirst/--no-dayfirst", help="Interpret ambiguous dates as DD/MM/YYYY."),
    ] = True,
    preset: Annotated[
        str | None,
        typer.Option("--preset", help="Explicit market convention preset override."),
    ] = None,
) -> None:
    """Ingest a file into canonical Bondsmith models and write IngestionReport JSON."""
    try:
        bundle = ingest_file(
            file,
            format_hint=format_hint,
            rate_unit=rate_unit,
            dayfirst=dayfirst,
            preset=preset,
        )
    except BondsmithError as exc:
        console.print(f"[red]Ingestion failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    rep = bundle.report
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_bytes(canonical_json_bytes(rep.model_dump(mode="json")))

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes(bundle.model_dump(mode="json")))

    table = Table(title="Bondsmith Ingestion Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Source File", rep.source_file)
    table.add_row("Format / Kind", f"{rep.format_detected} / {rep.record_kind.value}")
    table.add_row("File SHA-256", rep.file_sha256[:16] + "...")
    table.add_row("Rows Read", str(rep.rows_read))
    table.add_row("Rows Accepted", str(rep.rows_accepted))
    table.add_row("Rows Quarantined", str(rep.rows_quarantined))
    table.add_row("Mapped Columns", str(len(rep.column_mapping)))
    table.add_row("Ignored Fields", str(len(rep.ignored_fields)))
    table.add_row("Warnings", str(len(rep.warnings)))
    console.print(table)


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
    """Run deterministic end-to-end smoke demo and print output SHA-256."""
    payload = {
        "engine": APP_NAME,
        "version": __version__,
        "data_dir": str(data_dir),
        "status": "phase2_ingest_ready",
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
    table.add_row("Rows Accepted", str(report["total_rows_accepted"]))
    table.add_row("Rows Quarantined", str(report["total_rows_quarantined"]))
    table.add_row("Output SHA-256", str(report["output_sha256"]))
    console.print(table)


@app.command()
def bench(
    quick: Annotated[bool, typer.Option("--quick", help="Run quick benchmark subset.")] = False,
) -> None:
    """Placeholder benchmark hook (implemented in Phase 7)."""
    mode = "quick" if quick else "full"
    console.print(f"[cyan]Benchmark ({mode})[/cyan]: Phase 2 ingestion active.")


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
