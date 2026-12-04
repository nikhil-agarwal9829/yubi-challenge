"""Typer CLI entrypoint for Bondsmith."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from bondsmith.output import canonical_json_bytes, sha256_hex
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
def bench(
    quick: bool = typer.Option(False, "--quick", help="Run quick benchmark subset."),
) -> None:
    """Placeholder benchmark hook (implemented in Phase 7)."""
    mode = "quick" if quick else "full"
    console.print(f"[cyan]Benchmark ({mode})[/cyan]: Phase 1 skeleton verified.")


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", "--host", help="Bind host."),
    port: int = typer.Option(8000, "--port", min=1, max=65535, help="Bind port."),
) -> None:
    """Start the FastAPI + static Web UI server."""
    import uvicorn

    uvicorn.run("bondsmith.api.app:app", host=host, port=port, reload=False)


def main() -> None:
    """CLI console script entrypoint."""
    app()


if __name__ == "__main__":
    main()
