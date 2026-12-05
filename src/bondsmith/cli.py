"""Typer CLI entrypoint for Bondsmith."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from bondsmith.domain.errors import BondsmithError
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


def _parse_iso_opt(raw: str | None) -> date | None:
    if raw is None or not raw.strip():
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as exc:
        console.print(f"[red]Invalid date {raw!r}: expected YYYY-MM-DD[/red]")
        raise typer.Exit(code=1) from exc


def _normalise_cli_yield(raw_y: float | None) -> float | None:
    if raw_y is None:
        return None
    # CLI convention: --yield 7.4 means 7.4%, --yield 0.074 means 7.4% if <= 0.30
    return raw_y / 100.0 if abs(raw_y) > 0.30 else raw_y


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
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.output import canonical_json_bytes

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
def price(
    file: Annotated[Path, typer.Argument(help="Term sheet file (CSV/JSON/YAML/XLSX).")],
    ytm: Annotated[
        float | None, typer.Option("--yield", help="Yield (% if >0.3 else dec).")
    ] = None,
    clean_price: Annotated[float | None, typer.Option("--clean-price", help="Clean price.")] = None,
    dirty_price: Annotated[float | None, typer.Option("--dirty-price", help="Dirty price.")] = None,
    settle: Annotated[
        str | None, typer.Option("--settle", help="Settlement date YYYY-MM-DD.")
    ] = None,
    valuation_date: Annotated[
        str | None, typer.Option("--valuation-date", help="Valuation date YYYY-MM-DD.")
    ] = None,
    backend: Annotated[
        str | None,
        typer.Option("--backend", help="Pricing backend: scalar, numpy, or numba."),
    ] = None,
    out: Annotated[Path | None, typer.Option("--out", help="Write JSON pricing results.")] = None,
) -> None:
    """Price bond(s) from yield, clean price, dirty price, or file quotes."""
    from bondsmith.domain.settlement import resolve_settlement_date
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.output import canonical_json_bytes, sha256_hex
    from bondsmith.pricing import price_bond

    try:
        bundle = ingest_file(file)
        if not bundle.term_sheets:
            console.print("[red]No valid term sheets found in file.[/red]")
            raise typer.Exit(code=1)

        cli_settle = _parse_iso_opt(settle)
        cli_val = _parse_iso_opt(valuation_date)
        quotes_by_id = {q.bond_id: q for q in bundle.quotes}
        y_override = _normalise_cli_yield(ytm)

        results = []
        for ts in bundle.term_sheets:
            qt = quotes_by_id.get(ts.bond_id)
            resolved_settle = resolve_settlement_date(
                quote_settlement_date=cli_settle or (qt.settlement_date if qt else None),
                trade_date=qt.trade_date if qt else None,
                settlement_days=ts.settlement_days,
                cli_valuation_date=cli_val,
            )
            res = price_bond(
                ts,
                resolved_settle,
                ytm=y_override if y_override is not None else (qt.yield_rate if qt else None),
                clean_price=(
                    clean_price
                    if clean_price is not None
                    else (qt.clean_price if qt and y_override is None else None)
                ),
                dirty_price=(
                    dirty_price
                    if dirty_price is not None
                    else (qt.dirty_price if qt and y_override is None else None)
                ),
                backend=backend,
            )
            results.append(res)
    except BondsmithError as exc:
        console.print(f"[red]Pricing failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    payload = [r.model_dump(mode="json") for r in results]
    digest = sha256_hex(canonical_json_bytes(payload))
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes({"results": payload, "output_sha256": digest}))

    table = Table(title="Bondsmith Pricing Results")
    for col in ("Bond ID", "Settle", "Clean", "Dirty", "Accrued", "YTM (%)", "ModDur", "DV01"):
        table.add_column(col, justify="right" if col not in ("Bond ID", "Settle") else "left")
    for r in results[:20]:
        table.add_row(
            r.bond_id,
            r.settlement_date.isoformat(),
            f"{r.clean_price:.6f}",
            f"{r.dirty_price:.6f}",
            f"{r.accrued_interest:.6f}",
            f"{r.ytm * 100.0:.4f}",
            f"{r.modified_duration:.4f}",
            f"{r.dv01:.6f}",
        )
    console.print(table)
    console.print(f"Output SHA-256: {digest}")


@app.command(name="yield")
def yield_cmd(
    file: Annotated[Path, typer.Argument(help="Term sheet file.")],
    clean_price: Annotated[float | None, typer.Option("--clean-price", help="Clean price.")] = None,
    dirty_price: Annotated[float | None, typer.Option("--dirty-price", help="Dirty price.")] = None,
    settle: Annotated[
        str | None, typer.Option("--settle", help="Settlement date YYYY-MM-DD.")
    ] = None,
    valuation_date: Annotated[
        str | None, typer.Option("--valuation-date", help="Valuation date YYYY-MM-DD.")
    ] = None,
    backend: Annotated[
        str | None,
        typer.Option("--backend", help="Pricing backend: scalar, numpy, or numba."),
    ] = None,
) -> None:
    """Solve Yield-to-Maturity from clean or dirty market price."""
    from bondsmith.domain.settlement import resolve_settlement_date
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.pricing import price_bond, solve_ytm

    try:
        bundle = ingest_file(file)
        if not bundle.term_sheets:
            console.print("[red]No valid term sheets found in file.[/red]")
            raise typer.Exit(code=1)
        resolved_settle = resolve_settlement_date(
            quote_settlement_date=_parse_iso_opt(settle),
            cli_valuation_date=_parse_iso_opt(valuation_date),
        )
        table = Table(title="Bondsmith YTM Solver")
        for col in ("Bond ID", "YTM (%)", "Method", "Iterations", "Clean", "Dirty"):
            table.add_column(col)
        for ts in bundle.term_sheets[:20]:
            if backend is not None and backend.lower() != "scalar":
                pr = price_bond(
                    ts,
                    resolved_settle,
                    clean_price=clean_price,
                    dirty_price=dirty_price,
                    backend=backend,
                )
                table.add_row(
                    ts.bond_id,
                    f"{pr.ytm * 100.0:.6f}",
                    pr.backend_used,
                    "-",
                    f"{pr.clean_price:.6f}",
                    f"{pr.dirty_price:.6f}",
                )
            else:
                yres = solve_ytm(
                    ts, resolved_settle, clean_price=clean_price, dirty_price=dirty_price
                )
                table.add_row(
                    ts.bond_id,
                    f"{yres.ytm * 100.0:.6f}",
                    yres.method,
                    str(yres.iterations),
                    f"{yres.clean_price:.6f}",
                    f"{yres.dirty_price:.6f}",
                )
        console.print(table)
    except BondsmithError as exc:
        console.print(f"[red]YTM solve failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command()
def cashflows(
    file: Annotated[Path, typer.Argument(help="Term sheet file.")],
    settle: Annotated[
        str | None, typer.Option("--settle", help="Optional settlement date.")
    ] = None,
    out: Annotated[Path | None, typer.Option("--out", help="Write JSON schedule.")] = None,
) -> None:
    """Generate and print cash-flow schedule for bond(s) in file."""
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.output import canonical_json_bytes
    from bondsmith.schedule import generate_schedule

    try:
        bundle = ingest_file(file)
        if not bundle.term_sheets:
            console.print("[red]No valid term sheets found.[/red]")
            raise typer.Exit(code=1)
        settle_dt = _parse_iso_opt(settle)
        ts = bundle.term_sheets[0]
        cfs = generate_schedule(ts, settlement_date=settle_dt)
    except BondsmithError as exc:
        console.print(f"[red]Schedule generation failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes([c.model_dump(mode="json") for c in cfs]))

    table = Table(title=f"Cash Flows — {ts.bond_id} ({ts.day_count})")
    for col in (
        "#",
        "Accrual Start",
        "Accrual End",
        "Pay Date",
        "DCF",
        "Coupon",
        "Principal",
        "Stub",
    ):
        table.add_column(col)
    for cf in cfs:
        table.add_row(
            str(cf.period_index),
            cf.accrual_start.isoformat(),
            cf.accrual_end.isoformat(),
            cf.payment_date.isoformat(),
            f"{cf.dcf:.6f}",
            f"{cf.coupon_amount:.6f}",
            f"{cf.principal_amount:.6f}",
            "yes" if cf.is_stub else "no",
        )
    console.print(table)


@app.command()
def simulate(
    n: Annotated[int, typer.Option("--n", min=1, help="Number of bonds to simulate.")] = 1000,
    seed: Annotated[int, typer.Option("--seed", help="Deterministic random seed.")] = 42,
    out: Annotated[Path, typer.Option("--out", help="Output directory.")] = Path("data/sample"),
    chaos: Annotated[
        bool,
        typer.Option("--chaos/--no-chaos", help="Emit messy chaos files in all 6 formats."),
    ] = True,
) -> None:
    """Generate deterministic synthetic market data, curves, quotes, bidbook, and chaos files."""
    from bondsmith.sim import simulate_universe

    bundle = simulate_universe(n=n, seed=seed, out_dir=out, include_chaos=chaos)
    console.print(
        f"[green]Simulated[/green] {len(bundle.bonds)} bonds, {len(bundle.quotes)} quotes, "
        f"{len(bundle.written_files)} files -> {out}"
    )


@app.command()
def demand(
    bidbook: Annotated[Path, typer.Argument(help="Input bid book file (CSV/JSON/XLSX/YAML).")],
    issue_size: Annotated[float, typer.Option("--issue-size", help="Target issue quantity.")],
    term_sheet: Annotated[
        Path | None,
        typer.Option("--term-sheet", help="Optional reference TermSheet file for yield bids."),
    ] = None,
    settle: Annotated[
        str | None,
        typer.Option("--settle", help="Settlement date YYYY-MM-DD (used with --term-sheet)."),
    ] = None,
    mode: Annotated[
        str,
        typer.Option("--mode", help="Auction clearing mode: uniform or discriminatory."),
    ] = "uniform",
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Optional output JSON file for DemandResult."),
    ] = None,
) -> None:
    """Compute aggregate demand curve, price elasticity of demand, and auction clearing."""
    from bondsmith.demand import analyze_demand
    from bondsmith.domain.settlement import resolve_settlement_date
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.output import canonical_json_bytes

    if mode not in ("uniform", "discriminatory"):
        console.print(f"[red]Invalid --mode {mode!r}; choose 'uniform' or 'discriminatory'[/red]")
        raise typer.Exit(code=2)

    bundle = ingest_file(bidbook)
    ref_bond = None
    if term_sheet is not None:
        ts_bundle = ingest_file(term_sheet)
        if not ts_bundle.term_sheets:
            console.print(f"[red]No valid TermSheet in {term_sheet}[/red]")
            raise typer.Exit(code=1)
        ref_bond = ts_bundle.term_sheets[0]

    settle_dt = (
        resolve_settlement_date(
            cli_valuation_date=_parse_iso_opt(settle),
            config_valuation_date=ref_bond.issue_date if ref_bond is not None else None,
        )
        if (ref_bond is not None or settle is not None)
        else None
    )
    res = analyze_demand(
        bundle.bids,
        issue_size,
        bond=ref_bond,
        settlement_date=settle_dt,
        mode=mode,  # type: ignore[arg-type]
    )

    if res.warnings:
        for w_msg in res.warnings:
            console.print(f"[yellow]WARNING:[/yellow] {w_msg}")

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes(res.model_dump(mode="json")))

    table = Table(title=f"Bondsmith Demand Analysis ({res.auction_mode.value})")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Issue ID", res.issue_id)
    table.add_row("Issue Size", f"{res.issue_size:,.2f}")
    table.add_row("Total Bid Qty", f"{res.total_bid_quantity:,.2f}")
    table.add_row("Bid-to-Cover", f"{res.bid_to_cover:.4f}x")
    table.add_row(
        "Clearing Price", f"{res.clearing_price:.6f}" if res.clearing_price is not None else "N/A"
    )
    table.add_row(
        "Clearing Yield",
        f"{res.clearing_yield * 100:.4f}%" if res.clearing_yield is not None else "N/A",
    )
    table.add_row(
        f"Arc Elasticity (±{res.arc_window_bps or 10:.0f}bp)",
        f"{res.arc_elasticity:.4f}" if res.arc_elasticity is not None else "N/A",
    )
    table.add_row(
        "Point Elasticity",
        f"{res.point_elasticity:.4f}" if res.point_elasticity is not None else "N/A",
    )
    table.add_row(
        "Demand Sensitivity (/bp)",
        f"{res.demand_per_bp:,.2f}" if res.demand_per_bp is not None else "N/A",
    )
    if res.bid_yield_sd_bps is not None and res.bid_yield_iqr_bps is not None:
        table.add_row(
            "Bid Yield Dispersion",
            f"SD {res.bid_yield_sd_bps:.2f} bp | IQR {res.bid_yield_iqr_bps:.2f} bp",
        )
    if res.arc_elasticity_by_window:
        summary = " | ".join(
            f"±{k}: {v:.2f}" if v is not None else f"±{k}: N/A"
            for k, v in res.arc_elasticity_by_window.items()
        )
        table.add_row("Arc Sensitivity Table", summary)
    console.print(table)


@app.command()
def scenario(
    portfolio: Annotated[Path, typer.Argument(help="Portfolio term sheets file.")],
    shock: Annotated[
        str,
        typer.Option(
            "--shock", help="Shock spec e.g. +200bp, steepener, flattener, spread:+150bp."
        ),
    ] = "+100bp",
    curve_file: Annotated[
        Path | None,
        typer.Option("--curve", help="Optional par/zero curve file (defaults to sample NSS)."),
    ] = None,
    settle: Annotated[
        str | None,
        typer.Option("--settle", help="Settlement date YYYY-MM-DD."),
    ] = None,
    out: Annotated[
        Path | None,
        typer.Option("--out", help="Optional output JSON file for ScenarioResult."),
    ] = None,
) -> None:
    """Revalue a bond portfolio under a curve shock vs duration+convexity attribution."""
    from bondsmith.curves import bootstrap_curve
    from bondsmith.domain.settlement import resolve_settlement_date
    from bondsmith.ingest.pipeline import ingest_file
    from bondsmith.output import canonical_json_bytes
    from bondsmith.scenarios import parse_shock_spec, run_scenario
    from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE, sample_base_curve

    p_bundle = ingest_file(portfolio)
    if not p_bundle.term_sheets:
        console.print(f"[red]No valid TermSheets in {portfolio}[/red]")
        raise typer.Exit(code=1)

    c_bundle = ingest_file(curve_file) if curve_file is not None else None
    cfg_dt = (
        c_bundle.curve_points[0].as_of_date
        if c_bundle is not None and c_bundle.curve_points
        else DEFAULT_VALUATION_DATE
    )
    settle_dt = resolve_settlement_date(
        cli_valuation_date=_parse_iso_opt(settle),
        config_valuation_date=cfg_dt,
    )
    if c_bundle is not None:
        base_curve = bootstrap_curve(c_bundle.curve_points, as_of_date=settle_dt)
    else:
        base_curve = sample_base_curve(settle_dt)

    shock_obj = parse_shock_spec(shock)
    res = run_scenario(p_bundle.term_sheets, base_curve, shock_obj, settle_dt)

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(canonical_json_bytes(res.model_dump(mode="json")))

    table = Table(title=f"Bondsmith Scenario: {res.scenario_name}")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Bonds", str(len(res.bond_impacts)))
    table.add_row("Base Portfolio PV", f"{res.base_portfolio_pv:,.6f}")
    table.add_row("Shocked Portfolio PV", f"{res.shocked_portfolio_pv:,.6f}")
    table.add_row("Full Reval P&L", f"{res.pnl_full_reval:+,.6f}")
    table.add_row("Dur+Conv Approx P&L", f"{res.pnl_dur_conv_approx:+,.6f}")
    table.add_row("Approx Error", f"{res.approx_error:+,.8f}")
    console.print(table)


@app.command()
def demo(
    data_dir: Annotated[
        Path,
        typer.Option("--data-dir", help="Sample data directory."),
    ] = Path("data/sample"),
) -> None:
    """Run deterministic end-to-end smoke demo and print output SHA-256."""
    from bondsmith.runner import run_folder

    report = run_folder(data_dir, Path("/tmp/bondsmith_demo_out"))
    table = Table(title="Bondsmith Smoke Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="white")
    table.add_row("Engine", f"{APP_NAME} {__version__}")
    table.add_row("Data Dir", str(data_dir))
    table.add_row("Bonds Priced", str(report["bonds_priced"]))
    table.add_row("Output SHA-256", str(report["output_sha256"]))
    console.print(table)

    fallback_msgs = [
        str(w) for w in report.get("pricing_warnings", []) if "FALLBACK" in str(w).upper()
    ]
    if fallback_msgs:
        for w in fallback_msgs:
            console.print(f"[bold yellow]WARNING:[/bold yellow] {w}")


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
    valuation_date: Annotated[
        str | None,
        typer.Option("--valuation-date", help="Fallback valuation date YYYY-MM-DD."),
    ] = None,
    default_yield: Annotated[
        float | None,
        typer.Option("--default-yield", help="Fallback yield when bond has no quote."),
    ] = None,
    backend: Annotated[
        str | None,
        typer.Option("--backend", help="Pricing backend override: scalar, numpy, or numba."),
    ] = None,
    skip_tests: Annotated[
        bool,
        typer.Option("--skip-tests", help="Skip quick pytest verification during run."),
    ] = False,
    skip_bench: Annotated[
        bool,
        typer.Option("--skip-bench", help="Skip quick benchmark summary during run."),
    ] = False,
) -> None:
    """End-to-end deterministic run on data/sample (plus tests/bench) or custom --input folder."""
    from bondsmith.runner import run_folder

    target_dir = input_dir if input_dir is not None else Path("data/sample")
    if not target_dir.is_dir():
        console.print(f"[red]Input directory not found:[/red] {target_dir}")
        raise typer.Exit(code=1)

    stage_timings: dict[str, float] = {}
    report = run_folder(
        target_dir,
        out_dir,
        valuation_date=_parse_iso_opt(valuation_date),
        default_yield=_normalise_cli_yield(default_yield),
        backend=backend,
        stage_timings=stage_timings,
    )

    tests_sec: float | None = None
    bench_sec: float | None = None
    if input_dir is None:
        if not skip_tests:
            env = dict(os.environ)
            env.setdefault("BONDSMITH_TEST_PROFILE", "quick")
            t_test0 = time.perf_counter()
            proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], env=env, check=False)
            tests_sec = max(0.0, time.perf_counter() - t_test0)
            if proc.returncode != 0:
                raise typer.Exit(code=proc.returncode)
        if not skip_bench:
            t_bench0 = time.perf_counter()
            bench(smoke=True)
            bench_sec = max(0.0, time.perf_counter() - t_bench0)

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
    table.add_row("Bonds Priced", str(report["bonds_priced"]))
    table.add_row("Output SHA-256", str(report["output_sha256"]))
    console.print(table)

    fallback_msgs = [
        str(w) for w in report.get("pricing_warnings", []) if "FALLBACK" in str(w).upper()
    ]
    if fallback_msgs:
        for w in fallback_msgs:
            console.print(f"[bold yellow]WARNING:[/bold yellow] {w}")

    ingest_sec = stage_timings.get("ingest_sec", 0.0)
    pricing_sec = stage_timings.get("pricing_sec", 0.0)
    container_total = ingest_sec + pricing_sec + (tests_sec or 0.0) + (bench_sec or 0.0)
    build_sec_raw = os.getenv("BONDSMITH_DOCKER_BUILD_SEC")
    build_sec = float(build_sec_raw) if build_sec_raw and build_sec_raw.strip() else None

    timing_table = Table(title="Bondsmith Stage Timing Breakdown")
    timing_table.add_column("Stage", style="cyan")
    timing_table.add_column("Duration (s)", justify="right", style="white")
    if build_sec is not None:
        timing_table.add_row("Docker Build", f"{build_sec:.2f}")
    timing_table.add_row("Data Load / Ingest", f"{ingest_sec:.2f}")
    timing_table.add_row("Pricing Run", f"{pricing_sec:.2f}")
    if tests_sec is not None:
        timing_table.add_row("Tests (quick pytest)", f"{tests_sec:.2f}")
    if bench_sec is not None:
        timing_table.add_row("Smoke Bench (2k, 1 rep)", f"{bench_sec:.2f}")
    timing_table.add_row("Container Run Total", f"{container_total:.2f}")
    if build_sec is not None:
        timing_table.add_row("Total (Build + Run)", f"{build_sec + container_total:.2f}")
    console.print(timing_table)


@app.command()
def bench(
    smoke: Annotated[
        bool,
        typer.Option(
            "--smoke", help="Run minimal 2k-bond smoke benchmark (default backend, 1 rep)."
        ),
    ] = False,
    quick: Annotated[bool, typer.Option("--quick", help="Run quick 10k-bond benchmark.")] = False,
    max_n: Annotated[
        int, typer.Option("--max-n", help="Max scale in full benchmark mode.")
    ] = 1_000_000,
    repeats: Annotated[
        int, typer.Option("--repeats", help="Repeated runs per benchmark cell.")
    ] = 5,
    out_json: Annotated[
        Path | None, typer.Option("--out-json", help="Optional path for benchmark JSON.")
    ] = None,
    out_md: Annotated[
        Path | None, typer.Option("--out-md", help="Optional path for benchmark Markdown.")
    ] = None,
) -> None:
    """Run deterministic Bondsmith benchmarks (smoke=2k, quick=10k, full=up to max-n)."""
    if smoke:
        from bondsmith.benchmark import run_smoke_benchmark

        srep = run_smoke_benchmark(n_bonds=2000, out_json=out_json, out_md=out_md)
        env_label = srep.get("environment", {}).get("environment_label", "Host")
        st = Table(
            title=(
                f"Bondsmith Smoke Benchmark ({srep['n_bonds']:,} bonds, "
                f"{srep['backend']}, 1 rep, {env_label})"
            )
        )
        st.add_column("Stage", style="cyan")
        st.add_column("Throughput (bonds/s)", justify="right", style="white")
        st.add_column("Duration (ms)", justify="right", style="white")
        for label, key in (
            ("Cold E2E (schedules + price)", "cold_e2e"),
            ("Warm Kernel (price)", "warm_price"),
            ("Warm Kernel (risk)", "warm_risk"),
        ):
            d = srep[key]
            st.add_row(label, f"{d['bonds_per_sec']:,.0f}", f"{d['median_sec'] * 1000.0:.2f}")
        console.print(st)
        return

    from bondsmith.benchmark import run_benchmark_suite

    report = run_benchmark_suite(
        quick=quick, max_n=max_n, repeats=repeats, out_json=out_json, out_md=out_md
    )
    env_label = report.get("environment", {}).get("environment_label", "Host")

    e2e = report.get("end_to_end_cold") or {}
    e2e_het = e2e.get("heterogeneous") or {}
    e2e_reg = e2e.get("regular_fastpath") or {}
    if e2e_het or e2e_reg:
        e2e_table = Table(
            title=f"Bondsmith End-to-End Cold Summary ({report['mode']}, {env_label})"
        )
        for col in ("Portfolio", "Scale", "Backend", "Median bonds/s", "Median sec", "Speedup"):
            e2e_table.add_column(
                col,
                justify="right"
                if col in ("Scale", "Median bonds/s", "Median sec", "Speedup")
                else "left",
            )
        for portfolio_name, scale_dict in (
            ("heterogeneous", e2e_het),
            ("regular_fastpath", e2e_reg),
        ):
            for scale_k, bmap in scale_dict.items():
                for bname in ("scalar", "numpy", "numba"):
                    if bname not in bmap:
                        continue
                    d = bmap[bname]
                    sp = d.get("speedup_vs_scalar")
                    e2e_table.add_row(
                        portfolio_name,
                        f"{int(scale_k):,}",
                        bname,
                        f"{d['bonds_per_sec_median']:,.0f}",
                        f"{d['median_sec']:.4f}s",
                        f"{sp:.1f}x" if sp is not None else "-",
                    )
        console.print(e2e_table)

    table = Table(title=f"Bondsmith Kernel Summary ({report['mode']}, {env_label})")
    for col in ("Scale", "Op", "Backend", "Median bonds/s", "Speedup"):
        table.add_column(
            col, justify="right" if col in ("Scale", "Median bonds/s", "Speedup") else "left"
        )

    for scale_k, ops in report["throughput"].items():
        for op in ("price", "ytm", "risk"):
            if op not in ops:
                continue
            for bname in ("scalar", "numpy", "numba"):
                if bname not in ops[op]:
                    continue
                d = ops[op][bname]
                sp = d.get("speedup_vs_scalar")
                table.add_row(
                    f"{int(scale_k):,}",
                    op,
                    bname,
                    f"{d['bonds_per_sec_median']:,.0f}",
                    f"{sp:.1f}x" if sp is not None else "-",
                )
    console.print(table)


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
