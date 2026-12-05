"""Out-of-sample folder runner combining schema-tolerant ingestion and scalar pricing."""

from __future__ import annotations

import csv
import time
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

from bondsmith.conventions import CALENDAR_REGISTRY
from bondsmith.curves import bootstrap_curve
from bondsmith.demand import analyze_demand
from bondsmith.domain.errors import BondsmithError, ValuationDateError
from bondsmith.domain.models import Bid, CurvePoint, Quote, TermSheet
from bondsmith.domain.settlement import resolve_settlement_date
from bondsmith.ingest.pipeline import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing import resolve_backend
from bondsmith.scenarios import parse_shock_spec, run_scenario
from bondsmith.sim.nss_base import sample_base_curve
from bondsmith.version import APP_NAME, __version__

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".xlsx"}
IGNORED_METADATA_FILES = {"config.yaml", "manifest.json", "chaos_manifest.json"}


def _load_sample_config(input_dir: Path) -> tuple[date | None, float | None]:
    cfg_path = input_dir / "config.yaml"
    if not cfg_path.is_file():
        return None, None
    raw: Any = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return None, None
    val_dt_raw = raw.get("valuation_date")
    val_dt = date.fromisoformat(str(val_dt_raw)) if val_dt_raw else None
    sample_yld_raw = raw.get("default_sample_yield")
    sample_yld = float(sample_yld_raw) if sample_yld_raw is not None else None
    return val_dt, sample_yld


def run_folder(
    input_dir: Path,
    out_dir: Path,
    *,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    dayfirst: bool = True,
    preset: str | None = None,
    valuation_date: date | None = None,
    default_yield: float | None = None,
    backend: str | None = None,
    stage_timings: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Ingest every supported file in input_dir, price all accepted bonds, write outputs."""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    t_ingest_start = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_val_date, cfg_yield = _load_sample_config(input_dir)
    fallback_yield = default_yield if default_yield is not None else cfg_yield

    discovered = sorted(
        (
            p
            for p in input_dir.rglob("*")
            if (
                p.is_file()
                and not p.name.startswith(".")
                and p.name not in IGNORED_METADATA_FILES
                and p.suffix.lower() in SUPPORTED_EXTENSIONS
            )
        ),
        key=lambda p: p.relative_to(input_dir).as_posix(),
    )

    file_reports: list[dict[str, Any]] = []
    all_bonds: list[tuple[str, TermSheet]] = []
    quotes_by_id: dict[str, Quote] = {}
    all_bids: list[Bid] = []
    all_curve_pts: list[CurvePoint] = []

    total_rows_read = 0
    total_rows_accepted = 0
    total_rows_quarantined = 0

    for path in discovered:
        rel = path.relative_to(input_dir).as_posix()
        bundle = ingest_file(path, rate_unit=rate_unit, dayfirst=dayfirst, preset=preset)
        rep = bundle.report
        rep_dict = rep.model_dump(mode="json")
        rep_dict["relative_path"] = rel
        file_reports.append(rep_dict)

        total_rows_read += rep.rows_read
        total_rows_accepted += rep.rows_accepted
        total_rows_quarantined += rep.rows_quarantined

        for ts in bundle.term_sheets:
            all_bonds.append((rel, ts))
        for q_row in bundle.quotes:
            quotes_by_id[q_row.bond_id] = q_row
        all_bids.extend(bundle.bids)
        all_curve_pts.extend(bundle.curve_points)

    t_pricing_start = time.perf_counter()
    results: list[dict[str, Any]] = []
    pricing_warnings: list[str] = []
    backend_impl = resolve_backend(backend, batch=True)

    # First pass: resolve per-bond settlement date and quote input individually
    resolved_items: list[tuple[int, str, TermSheet, date, str, float]] = []
    for rel, ts in all_bonds:
        qt = quotes_by_id.get(ts.bond_id)
        try:
            if qt is not None and qt.settlement_date is not None:
                settle = qt.settlement_date
            elif qt is not None and qt.trade_date is not None:
                cal = CALENDAR_REGISTRY.get(ts.calendar)
                settle = cal.advance_business_days(qt.trade_date, ts.settlement_days)
            else:
                settle = resolve_settlement_date(
                    cli_valuation_date=valuation_date,
                    config_valuation_date=cfg_val_date,
                )

            if qt is not None and qt.yield_rate is not None:
                q_mode, q_val = "yield", float(qt.yield_rate)
            elif qt is not None and qt.clean_price is not None:
                q_mode, q_val = "clean_price", float(qt.clean_price)
            elif qt is not None and qt.dirty_price is not None:
                q_mode, q_val = "dirty_price", float(qt.dirty_price)
            elif fallback_yield is not None:
                q_mode, q_val = "yield", float(fallback_yield)
            else:
                raise ValuationDateError(
                    f"Bond {ts.bond_id} has no quote and no fallback yield configured"
                )
            resolved_items.append((len(resolved_items), rel, ts, settle, q_mode, q_val))
        except BondsmithError as exc:
            pricing_warnings.append(f"{rel} ({ts.bond_id}): {exc}")

    # Second pass: batch price grouped by quote source while preserving deterministic ordering
    row_by_pos: dict[int, dict[str, Any]] = {}
    for mode_key in ("yield", "clean_price", "dirty_price"):
        grp = [it for it in resolved_items if it[4] == mode_key]
        if not grp:
            continue
        try:
            b_list = [it[2] for it in grp]
            s_list = [it[3] for it in grp]
            q_arr = [it[5] for it in grp]
            bres = backend_impl.price_batch(
                b_list,
                s_list,
                ytms=q_arr if mode_key == "yield" else None,
                clean_prices=q_arr if mode_key == "clean_price" else None,
                dirty_prices=q_arr if mode_key == "dirty_price" else None,
            )
            for k_idx, (pos, rel, ts, settle, _, _) in enumerate(grp):
                row_by_pos[pos] = {
                    "file": rel,
                    "bond_id": ts.bond_id,
                    "settlement_date": settle.isoformat(),
                    "clean_price": round(float(bres.clean_prices[k_idx]), 8),
                    "dirty_price": round(float(bres.dirty_prices[k_idx]), 8),
                    "accrued_interest": round(float(bres.accrued_interests[k_idx]), 8),
                    "ytm": round(float(bres.ytms[k_idx]), 10),
                    "macaulay_duration": round(float(bres.macaulay_durations[k_idx]), 8),
                    "modified_duration": round(float(bres.modified_durations[k_idx]), 8),
                    "convexity": round(float(bres.convexities[k_idx]), 8),
                    "dv01": round(float(bres.dv01s[k_idx]), 8),
                    "yield_elasticity": round(float(bres.yield_elasticities[k_idx]), 8),
                    "quote_source": mode_key,
                    "backend": backend_impl.name,
                    "status": "priced",
                }
        except BondsmithError:
            # Isolate bad rows individually so a single invalid bond never breaks the batch
            for pos, rel, ts, settle, _, q_val in grp:
                try:
                    priced = backend_impl.price_single(
                        ts,
                        settle,
                        ytm=q_val if mode_key == "yield" else None,
                        clean_price=q_val if mode_key == "clean_price" else None,
                        dirty_price=q_val if mode_key == "dirty_price" else None,
                    )
                    row_by_pos[pos] = {
                        "file": rel,
                        "bond_id": priced.bond_id,
                        "settlement_date": priced.settlement_date.isoformat(),
                        "clean_price": round(priced.clean_price, 8),
                        "dirty_price": round(priced.dirty_price, 8),
                        "accrued_interest": round(priced.accrued_interest, 8),
                        "ytm": round(priced.ytm, 10),
                        "macaulay_duration": round(priced.macaulay_duration, 8),
                        "modified_duration": round(priced.modified_duration, 8),
                        "convexity": round(priced.convexity, 8),
                        "dv01": round(priced.dv01, 8),
                        "yield_elasticity": round(priced.yield_elasticity, 8),
                        "quote_source": priced.quote_source,
                        "backend": priced.backend_used,
                        "status": "priced",
                    }
                except BondsmithError as exc:
                    pricing_warnings.append(f"{rel} ({ts.bond_id}): {exc}")

    results = [row_by_pos[pos] for pos in sorted(row_by_pos)]
    results_bytes = canonical_json_bytes({"results": results})
    # Compute backend-invariant valuation hash excluding execution label metadata
    hash_rows = [{k: v for k, v in row.items() if k != "backend"} for row in results]
    output_hash = sha256_hex(canonical_json_bytes({"results": hash_rows}))

    demand_sha256: str | None = None
    if all_bids:
        total_bid_qty = sum(b.quantity for b in all_bids)
        issue_size = max(1.0, round(0.65 * total_bid_qty, 2))
        ref_bond = next(
            (ts for _, ts in all_bonds if ts.bond_id == all_bids[0].issue_id),
            None,
        )
        d_settle: date | None = cfg_val_date or valuation_date
        if ref_bond is not None and d_settle is not None and d_settle < ref_bond.issue_date:
            d_settle = ref_bond.issue_date
        demand_res = analyze_demand(
            all_bids,
            issue_size,
            bond=ref_bond,
            settlement_date=d_settle,
            mode="uniform",
        )
        pricing_warnings.extend(demand_res.warnings)
        demand_bytes = canonical_json_bytes(demand_res.model_dump(mode="json"))
        demand_sha256 = sha256_hex(demand_bytes)
        (out_dir / "demand.json").write_bytes(demand_bytes)

    scenario_sha256: str | None = None
    if all_bonds and (cfg_val_date is not None or valuation_date is not None):
        sc_settle = resolve_settlement_date(
            cli_valuation_date=valuation_date,
            config_valuation_date=cfg_val_date,
        )
        # Deduplicate valid portfolio bonds on sc_settle so chaos copies don't double-count
        seen_ids: set[str] = set()
        sc_portfolio: list[TermSheet] = []
        for _, ts in all_bonds:
            if ts.bond_id not in seen_ids and ts.issue_date <= sc_settle < ts.maturity_date:
                seen_ids.add(ts.bond_id)
                sc_portfolio.append(ts)
        if sc_portfolio:
            if all_curve_pts:
                dedup_pts: dict[float, CurvePoint] = {}
                for cp in all_curve_pts:
                    dedup_pts.setdefault(cp.tenor_years, cp)
                base_curve = bootstrap_curve(
                    list(dedup_pts.values()),
                    as_of_date=sc_settle,
                    interpolation="monotone_convex",
                )
            else:
                base_curve = sample_base_curve(sc_settle)
            sc_res = run_scenario(
                sc_portfolio,
                base_curve,
                parse_shock_spec("+100bp"),
                sc_settle,
            )
            sc_bytes = canonical_json_bytes(sc_res.model_dump(mode="json"))
            scenario_sha256 = sha256_hex(sc_bytes)
            (out_dir / "scenario.json").write_bytes(sc_bytes)

    aggregate_report: dict[str, Any] = {
        "engine": APP_NAME,
        "version": __version__,
        "input_dir": str(input_dir),
        "files_processed": len(file_reports),
        "total_rows_read": total_rows_read,
        "total_rows_accepted": total_rows_accepted,
        "total_rows_quarantined": total_rows_quarantined,
        "bonds_priced": len(results),
        "pricing_warnings": pricing_warnings,
        "files": file_reports,
        "output_sha256": output_hash,
        "demand_sha256": demand_sha256,
        "scenario_sha256": scenario_sha256,
    }

    (out_dir / "results.json").write_bytes(results_bytes)
    (out_dir / "ingestion_report.json").write_bytes(canonical_json_bytes(aggregate_report))
    with (out_dir / "output_hash.txt").open("w", encoding="utf-8", newline="\n") as fh_hash:
        fh_hash.write(f"{output_hash}\n")

    fieldnames = [
        "file",
        "bond_id",
        "settlement_date",
        "clean_price",
        "dirty_price",
        "accrued_interest",
        "ytm",
        "macaulay_duration",
        "modified_duration",
        "convexity",
        "dv01",
        "yield_elasticity",
        "quote_source",
        "backend",
        "status",
    ]
    with (out_dir / "results.csv").open("w", newline="\n", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)

    if stage_timings is not None:
        t_end = time.perf_counter()
        stage_timings["ingest_sec"] = max(0.0, t_pricing_start - t_ingest_start)
        stage_timings["pricing_sec"] = max(0.0, t_end - t_pricing_start)

    return aggregate_report
