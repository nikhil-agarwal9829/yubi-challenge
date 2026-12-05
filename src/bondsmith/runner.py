"""Out-of-sample folder runner combining schema-tolerant ingestion and multi-backend pricing."""

from __future__ import annotations

import csv
import math
import os
import time
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

from bondsmith.conventions import CALENDAR_REGISTRY
from bondsmith.curves import bootstrap_curve, price_off_curve
from bondsmith.demand import analyze_demand
from bondsmith.domain.errors import BondsmithError, ValidationError
from bondsmith.domain.models import Bid, Curve, CurvePoint, PricingResult, Quote, TermSheet
from bondsmith.domain.settlement import (
    resolve_settlement_date,
    resolve_settlement_date_with_source,
)
from bondsmith.ingest.pipeline import ingest_file
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing import resolve_backend
from bondsmith.scenarios import parse_shock_spec, run_scenario
from bondsmith.sim.nss_base import sample_base_curve
from bondsmith.version import APP_NAME, __version__

SUPPORTED_EXTENSIONS = {".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml", ".xlsx"}
IGNORED_METADATA_FILES = {"config.yaml", "manifest.json", "chaos_manifest.json"}
DEFAULT_BUNDLED_VALUATION_DATE = date(2026, 12, 4)
DEFAULT_BUNDLED_YIELD = 0.074563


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


def _load_bundled_default_config() -> tuple[date, float]:
    """Load deterministic bundled fallback defaults from data/sample/config.yaml."""
    candidates = [
        Path("data/sample"),
        Path(__file__).resolve().parents[2] / "data" / "sample",
    ]
    for cand in candidates:
        val_dt, yld = _load_sample_config(cand)
        if val_dt is not None and yld is not None:
            return val_dt, yld
    return DEFAULT_BUNDLED_VALUATION_DATE, DEFAULT_BUNDLED_YIELD


def _resolve_env_default_yield() -> float | None:
    raw = os.getenv("BONDSMITH_DEFAULT_YIELD", "").strip()
    if not raw:
        return None
    try:
        val = float(raw[:-1]) / 100.0 if raw.endswith("%") else float(raw)
    except ValueError as exc:
        raise ValidationError(
            f"Invalid BONDSMITH_DEFAULT_YIELD '{raw}': expected finite float"
        ) from exc
    if not math.isfinite(val):
        raise ValidationError(f"Invalid non-finite BONDSMITH_DEFAULT_YIELD '{raw}'")
    return val / 100.0 if abs(val) > 0.30 else val


def _pricing_result_to_row(rel: str, priced: PricingResult, quote_source: str) -> dict[str, Any]:
    return {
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
        "quote_source": quote_source,
        "backend": priced.backend_used,
        "status": "priced",
    }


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
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    t_ingest_start = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_val_date, cfg_yield = _load_sample_config(input_dir)
    bundled_val_date, bundled_yield = _load_bundled_default_config()

    env_default_yield = _resolve_env_default_yield()
    if default_yield is not None:
        explicit_default_yield: float | None = default_yield
        explicit_yield_source = "--default-yield"
    elif env_default_yield is not None:
        explicit_default_yield = env_default_yield
        explicit_yield_source = "BONDSMITH_DEFAULT_YIELD"
    elif cfg_yield is not None:
        explicit_default_yield = cfg_yield
        explicit_yield_source = "config.yaml default_sample_yield"
    else:
        explicit_default_yield = None
        explicit_yield_source = ""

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
        for q_item in bundle.quotes:
            quotes_by_id[q_item.bond_id] = q_item
        all_bids.extend(bundle.bids)
        all_curve_pts.extend(bundle.curve_points)

    t_pricing_start = time.perf_counter()
    pricing_warnings: list[str] = []
    backend_impl = resolve_backend(backend, batch=True)

    curve_as_of_date = min(cp.as_of_date for cp in all_curve_pts) if all_curve_pts else None
    dedup_curve_pts: list[CurvePoint] = []
    if all_curve_pts:
        dedup_map: dict[float, CurvePoint] = {}
        for cp in all_curve_pts:
            dedup_map.setdefault(cp.tenor_years, cp)
        dedup_curve_pts = list(dedup_map.values())

    input_curve_cache: dict[date, Curve] = {}

    def _get_input_curve(as_of: date) -> Curve | None:
        if not dedup_curve_pts:
            return None
        if as_of not in input_curve_cache:
            input_curve_cache[as_of] = bootstrap_curve(
                dedup_curve_pts,
                as_of_date=as_of,
                interpolation="monotone_convex",
            )
        return input_curve_cache[as_of]

    # First pass: resolve per-bond settlement date and pricing source using documented fallbacks
    # Settlement: quote -> trade_date+days -> CLI/env -> input config -> input curve -> bundled
    # Pricing: quote (yield/clean/dirty/spread) -> input curve -> explicit default -> bundled yield
    batch_items: list[tuple[int, str, TermSheet, date, str, str, float]] = []
    curve_items: list[tuple[int, str, TermSheet, date, str, float]] = []
    used_bundled_val_date = False
    used_explicit_default_count = 0
    used_bundled_yield_count = 0
    used_bundled_spread_curve = False
    item_idx = 0

    for rel, ts in all_bonds:
        qt = quotes_by_id.get(ts.bond_id)
        try:
            if qt is not None and qt.settlement_date is not None:
                settle = qt.settlement_date
                settle_source = "quote_settlement"
            elif qt is not None and qt.trade_date is not None:
                cal = CALENDAR_REGISTRY.get(ts.calendar)
                settle = cal.advance_business_days(qt.trade_date, ts.settlement_days)
                settle_source = "trade_date"
            else:
                settle, settle_source = resolve_settlement_date_with_source(
                    cli_valuation_date=valuation_date,
                    config_valuation_date=cfg_val_date,
                    curve_as_of_date=curve_as_of_date,
                    fallback_valuation_date=bundled_val_date,
                )
            if settle_source == "bundled_default":
                used_bundled_val_date = True

            if qt is not None and qt.yield_rate is not None:
                batch_items.append(
                    (item_idx, rel, ts, settle, "yield", "yield", float(qt.yield_rate))
                )
            elif qt is not None and qt.clean_price is not None:
                batch_items.append(
                    (item_idx, rel, ts, settle, "clean_price", "clean_price", float(qt.clean_price))
                )
            elif qt is not None and qt.dirty_price is not None:
                batch_items.append(
                    (item_idx, rel, ts, settle, "dirty_price", "dirty_price", float(qt.dirty_price))
                )
            elif qt is not None and qt.spread_bps is not None:
                curve_items.append((item_idx, rel, ts, settle, "spread", float(qt.spread_bps)))
            elif dedup_curve_pts:
                curve_items.append((item_idx, rel, ts, settle, "curve", 0.0))
            elif explicit_default_yield is not None:
                used_explicit_default_count += 1
                batch_items.append(
                    (
                        item_idx,
                        rel,
                        ts,
                        settle,
                        "yield",
                        "default_yield",
                        float(explicit_default_yield),
                    )
                )
            else:
                used_bundled_yield_count += 1
                batch_items.append(
                    (
                        item_idx,
                        rel,
                        ts,
                        settle,
                        "yield",
                        "default_yield",
                        float(bundled_yield),
                    )
                )
            item_idx += 1
        except BondsmithError as exc:
            pricing_warnings.append(f"{rel} ({ts.bond_id}): {exc}")

    if used_bundled_val_date:
        pricing_warnings.append(
            "FALLBACK WARNING: No settlement_date, trade_date, --valuation-date, "
            "BONDSMITH_VALUATION_DATE, input config.yaml, or curve as_of_date found; "
            f"used bundled default valuation_date={bundled_val_date.isoformat()} "
            "(from data/sample/config.yaml)."
        )
    if used_explicit_default_count > 0:
        pricing_warnings.append(
            f"FALLBACK NOTICE: Priced {used_explicit_default_count} unquoted bond(s) using "
            f"{explicit_yield_source}={explicit_default_yield} (quote_source='default_yield')."
        )
    if used_bundled_yield_count > 0:
        pricing_warnings.append(
            "FALLBACK WARNING: No quote, input curve file, --default-yield, "
            "BONDSMITH_DEFAULT_YIELD, or input config.yaml default_sample_yield found; "
            f"priced {used_bundled_yield_count} unquoted bond(s) with bundled "
            f"default_sample_yield={bundled_yield} (from data/sample/config.yaml, "
            "quote_source='default_yield')."
        )

    # Second pass: batch price yield/clean/dirty groups while preserving deterministic ordering
    row_by_pos: dict[int, dict[str, Any]] = {}
    for mode_key in ("yield", "clean_price", "dirty_price"):
        grp = [it for it in batch_items if it[4] == mode_key]
        if not grp:
            continue
        try:
            b_list = [it[2] for it in grp]
            s_list = [it[3] for it in grp]
            q_arr = [it[6] for it in grp]
            bres = backend_impl.price_batch(
                b_list,
                s_list,
                ytms=q_arr if mode_key == "yield" else None,
                clean_prices=q_arr if mode_key == "clean_price" else None,
                dirty_prices=q_arr if mode_key == "dirty_price" else None,
            )
            for k_idx, (pos, rel, ts, settle, _, q_src, _) in enumerate(grp):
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
                    "quote_source": q_src,
                    "backend": backend_impl.name,
                    "status": "priced",
                }
        except BondsmithError:
            # Isolate bad rows individually so a single invalid bond never breaks the batch
            for pos, rel, ts, settle, _, q_src, q_val in grp:
                try:
                    priced = backend_impl.price_single(
                        ts,
                        settle,
                        ytm=q_val if mode_key == "yield" else None,
                        clean_price=q_val if mode_key == "clean_price" else None,
                        dirty_price=q_val if mode_key == "dirty_price" else None,
                    )
                    row_by_pos[pos] = _pricing_result_to_row(rel, priced, q_src)
                except BondsmithError as exc:
                    pricing_warnings.append(f"{rel} ({ts.bond_id}): {exc}")

    # Third pass: price bonds off input curve (or spread over curve)
    for pos, rel, ts, settle, q_src, spread_bps in curve_items:
        try:
            eff_curve = _get_input_curve(settle)
            if eff_curve is None:
                eff_curve = sample_base_curve(settle)
                used_bundled_spread_curve = True
            priced = price_off_curve(ts, settle, eff_curve, spread_bps=spread_bps)
            row_by_pos[pos] = _pricing_result_to_row(rel, priced, q_src)
        except BondsmithError as exc:
            pricing_warnings.append(f"{rel} ({ts.bond_id}): {exc}")

    if used_bundled_spread_curve:
        pricing_warnings.append(
            "FALLBACK WARNING: Spread quote(s) priced against bundled sample curve because no "
            "curve file was found in the input directory."
        )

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
        d_settle = resolve_settlement_date(
            cli_valuation_date=valuation_date,
            config_valuation_date=cfg_val_date,
            curve_as_of_date=curve_as_of_date,
            fallback_valuation_date=bundled_val_date,
        )
        if ref_bond is not None and d_settle < ref_bond.issue_date:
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
    if all_bonds:
        sc_settle = resolve_settlement_date(
            cli_valuation_date=valuation_date,
            config_valuation_date=cfg_val_date,
            curve_as_of_date=curve_as_of_date,
            fallback_valuation_date=bundled_val_date,
        )
        # Deduplicate valid portfolio bonds on sc_settle so chaos copies don't double-count
        seen_ids: set[str] = set()
        sc_portfolio: list[TermSheet] = []
        for _, ts in all_bonds:
            if ts.bond_id not in seen_ids and ts.issue_date <= sc_settle < ts.maturity_date:
                seen_ids.add(ts.bond_id)
                sc_portfolio.append(ts)
        if sc_portfolio:
            sc_curve = _get_input_curve(sc_settle) or sample_base_curve(sc_settle)
            sc_res = run_scenario(
                sc_portfolio,
                sc_curve,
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
