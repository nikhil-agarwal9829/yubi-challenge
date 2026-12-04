"""Deterministic market-data simulator orchestrator (`bondsmith simulate` / `make data`)."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from bondsmith.curves.bootstrap import bootstrap_curve
from bondsmith.domain.models import Bid, Curve, Quote, TermSheet
from bondsmith.sim.bidbook import generate_bidbook
from bondsmith.sim.chaos import write_chaos_files
from bondsmith.sim.dynamics import CurvePanelDay, generate_curve_panel
from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE, default_gsec_nss, sample_par_curve_points
from bondsmith.sim.quotes import generate_quotes
from bondsmith.sim.universe import generate_universe


@dataclass(frozen=True)
class SimulationBundle:
    """In-memory and on-disk outputs of a deterministic simulation run."""

    seed: int
    as_of_date: date
    base_curve: Curve
    curve_panel: list[CurvePanelDay]
    bonds: list[TermSheet]
    quotes: list[Quote]
    bids: list[Bid]
    written_files: tuple[Path, ...]


def _write_universe_csv(bonds: list[TermSheet], path: Path) -> None:
    fieldnames = [
        "bond_id",
        "isin",
        "name",
        "issuer",
        "sector",
        "rating",
        "currency",
        "market",
        "instrument_type",
        "preset",
        "face_value",
        "issue_date",
        "first_coupon_date",
        "penultimate_coupon_date",
        "maturity_date",
        "coupon_type",
        "coupon_rate",
        "coupon_steps",
        "frequency",
        "day_count",
        "business_day_convention",
        "calendar",
        "end_of_month",
        "settlement_days",
        "record_date_days",
        "redemption_value",
        "amortisation_schedule",
    ]
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for b in bonds:
            writer.writerow(
                {
                    "bond_id": b.bond_id,
                    "isin": b.isin or "",
                    "name": b.name or "",
                    "issuer": b.issuer or "",
                    "sector": b.sector or "",
                    "rating": b.rating or "",
                    "currency": b.currency,
                    "market": b.market or "",
                    "instrument_type": b.instrument_type.value,
                    "preset": b.preset or "",
                    "face_value": b.face_value,
                    "issue_date": b.issue_date.isoformat(),
                    "first_coupon_date": b.first_coupon_date.isoformat()
                    if b.first_coupon_date
                    else "",
                    "penultimate_coupon_date": b.penultimate_coupon_date.isoformat()
                    if b.penultimate_coupon_date
                    else "",
                    "maturity_date": b.maturity_date.isoformat(),
                    "coupon_type": b.coupon_type.value,
                    "coupon_rate": b.coupon_rate if b.coupon_rate is not None else 0.0,
                    "coupon_steps": json.dumps(
                        [
                            {"effective_date": s.effective_date.isoformat(), "rate": s.rate}
                            for s in b.coupon_steps
                        ]
                    )
                    if b.coupon_steps
                    else "",
                    "frequency": b.frequency,
                    "day_count": b.day_count,
                    "business_day_convention": b.business_day_convention,
                    "calendar": b.calendar,
                    "end_of_month": str(b.end_of_month).lower(),
                    "settlement_days": b.settlement_days,
                    "record_date_days": b.record_date_days
                    if b.record_date_days is not None
                    else "",
                    "redemption_value": b.redemption_value
                    if b.redemption_value is not None
                    else "",
                    "amortisation_schedule": json.dumps(
                        [
                            {"date": a.date.isoformat(), "principal_pct": a.principal_pct}
                            for a in b.amortisation_schedule
                        ]
                    )
                    if b.amortisation_schedule
                    else "",
                }
            )


def _write_quotes_csv(quotes: list[Quote], path: Path) -> None:
    fieldnames = [
        "bond_id",
        "settlement_date",
        "quote_type",
        "clean_price",
        "dirty_price",
        "yield_rate",
        "bid",
        "ask",
        "is_stale",
    ]
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for q in quotes:
            writer.writerow(
                {
                    "bond_id": q.bond_id,
                    "settlement_date": q.settlement_date.isoformat() if q.settlement_date else "",
                    "quote_type": q.quote_type.value if q.quote_type else "",
                    "clean_price": q.clean_price if q.clean_price is not None else "",
                    "dirty_price": q.dirty_price if q.dirty_price is not None else "",
                    "yield_rate": q.yield_rate if q.yield_rate is not None else "",
                    "bid": q.bid if q.bid is not None else "",
                    "ask": q.ask if q.ask is not None else "",
                    "is_stale": str(q.is_stale).lower(),
                }
            )


def _write_curve_csv(curve: Curve, path: Path) -> None:
    fieldnames = [
        "curve_id",
        "as_of_date",
        "tenor",
        "tenor_years",
        "par_yield",
        "zero_rate",
        "discount_factor",
    ]
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for p in curve.points:
            writer.writerow(
                {
                    "curve_id": p.curve_id,
                    "as_of_date": p.as_of_date.isoformat(),
                    "tenor": p.tenor or "",
                    "tenor_years": p.tenor_years,
                    "par_yield": round(p.par_yield, 8) if p.par_yield is not None else "",
                    "zero_rate": round(p.zero_rate, 8) if p.zero_rate is not None else "",
                    "discount_factor": round(p.discount_factor, 10)
                    if p.discount_factor is not None
                    else "",
                }
            )


def _write_bidbook_csv(bids: list[Bid], path: Path) -> None:
    fieldnames = ["issue_id", "investor_id", "bid_yield", "quantity"]
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for b in bids:
            writer.writerow(
                {
                    "issue_id": b.issue_id,
                    "investor_id": b.investor_id,
                    "bid_yield": b.bid_yield if b.bid_yield is not None else "",
                    "quantity": b.quantity,
                }
            )


def _write_hand_readable_term_sheets(out_dir: Path) -> list[Path]:
    """Emit ~6 hand-readable YAML/JSON term sheets showcasing every market preset."""
    ts_dir = out_dir / "term_sheets"
    ts_dir.mkdir(parents=True, exist_ok=True)
    specs: list[tuple[str, dict[str, object]]] = [
        (
            "01_in_gsec_10y.yaml",
            {
                "bond_id": "SAMPLE_IN_GSEC_10Y",
                "isin": "IN0020260011",
                "name": "7.30% GS 2036",
                "issuer": "Government of India",
                "rating": "SOV",
                "currency": "INR",
                "market": "IN",
                "instrument_type": "gsec",
                "preset": "IN_GSEC",
                "face_value": 100.0,
                "issue_date": "2026-06-15",
                "maturity_date": "2036-06-15",
                "coupon_type": "fixed",
                "coupon_rate": 0.073,
                "frequency": 2,
                "day_count": "30/360_US",
                "business_day_convention": "Following",
                "calendar": "IN_NSE",
            },
        ),
        (
            "02_in_tbill_182d.yaml",
            {
                "bond_id": "SAMPLE_IN_TBILL_182D",
                "isin": "IN0020260029",
                "name": "182D GOI T-Bill Mar 2027",
                "issuer": "Government of India",
                "rating": "SOV",
                "currency": "INR",
                "market": "IN",
                "instrument_type": "tbill",
                "preset": "IN_TBILL",
                "face_value": 100.0,
                "issue_date": "2026-09-18",
                "maturity_date": "2027-03-19",
                "coupon_type": "tbill_discount",
                "coupon_rate": 0.0,
                "frequency": 0,
                "day_count": "ACT/365F",
                "business_day_convention": "Preceding",
                "calendar": "IN_NSE",
            },
        ),
        (
            "03_in_corp_sebi.yaml",
            {
                "bond_id": "SAMPLE_IN_CORP_AAA",
                "isin": "INE001A08991",
                "name": "NABARD 7.85% 2031",
                "issuer": "NABARD",
                "rating": "AAA",
                "currency": "INR",
                "market": "IN",
                "instrument_type": "corp_bond",
                "preset": "IN_CORP_SEBI",
                "face_value": 100.0,
                "issue_date": "2025-11-20",
                "maturity_date": "2031-11-20",
                "coupon_type": "fixed",
                "coupon_rate": 0.0785,
                "frequency": 1,
                "day_count": "ACT/ACT_ICMA",
                "business_day_convention": "Following",
                "calendar": "IN_NSE",
            },
        ),
        (
            "04_us_tsy_5y.json",
            {
                "bond_id": "SAMPLE_US_TSY_5Y",
                "isin": "US91282CJV46",
                "name": "UST 4.25% Nov 2031",
                "issuer": "US Treasury",
                "rating": "AAA",
                "currency": "USD",
                "market": "US",
                "instrument_type": "gsec",
                "preset": "US_TSY",
                "face_value": 100.0,
                "issue_date": "2026-11-15",
                "maturity_date": "2031-11-15",
                "coupon_type": "fixed",
                "coupon_rate": 0.0425,
                "frequency": 2,
                "day_count": "ACT/ACT_ICMA",
                "business_day_convention": "Following",
                "calendar": "US_SIFMA",
            },
        ),
        (
            "05_eurobond_stepup.json",
            {
                "bond_id": "SAMPLE_EURO_STEPUP",
                "isin": "XS2900001234",
                "name": "Euro Corp Step-Up 2032",
                "issuer": "Euro Infra SA",
                "rating": "AA",
                "currency": "EUR",
                "market": "EU",
                "instrument_type": "step_up",
                "preset": "EUROBOND",
                "face_value": 100.0,
                "issue_date": "2025-06-30",
                "maturity_date": "2032-06-30",
                "coupon_type": "step_up",
                "coupon_rate": 0.038,
                "coupon_steps": [
                    {"effective_date": "2025-06-30", "rate": 0.038},
                    {"effective_date": "2028-06-30", "rate": 0.045},
                ],
                "frequency": 1,
                "day_count": "30E/360",
                "business_day_convention": "ModifiedFollowing",
                "calendar": "WeekendsOnly",
                "end_of_month": True,
            },
        ),
        (
            "06_zero_coupon_eom.json",
            {
                "bond_id": "SAMPLE_ZERO_2035",
                "isin": "INE002Z01018",
                "name": "Infra Zero 2035",
                "issuer": "REC Limited",
                "rating": "AAA",
                "currency": "INR",
                "market": "IN",
                "instrument_type": "zero_coupon",
                "face_value": 100.0,
                "issue_date": "2024-02-29",
                "maturity_date": "2035-02-28",
                "coupon_type": "zero",
                "coupon_rate": 0.0,
                "frequency": 0,
                "day_count": "ACT/365F",
                "business_day_convention": "ModifiedFollowing",
                "calendar": "IN_NSE",
                "end_of_month": True,
            },
        ),
    ]
    written: list[Path] = []
    for fname, payload in specs:
        fpath = ts_dir / fname
        if fname.endswith(".yaml"):
            with fpath.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(yaml.safe_dump(payload, sort_keys=False))
        else:
            with fpath.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(payload, indent=2) + "\n")
        written.append(fpath)
    return written


def simulate_universe(
    n: int = 1000,
    seed: int = 42,
    *,
    out_dir: Path | None = None,
    include_chaos: bool = True,
    as_of_date: date = DEFAULT_VALUATION_DATE,
) -> SimulationBundle:
    """Generate deterministic curve, curve panel, bond universe, quotes, bidbook, and chaos."""
    nss = default_gsec_nss(as_of_date)
    par_pts = sample_par_curve_points(nss)
    base_curve = bootstrap_curve(par_pts, interpolation="monotone_convex", as_of_date=as_of_date)
    panel = generate_curve_panel(nss, n_days=20, seed=seed, mode="pca", calendar="IN_NSE")
    bonds = generate_universe(n, seed=seed, as_of_date=as_of_date)
    quotes = generate_quotes(bonds, base_curve, as_of_date=as_of_date, seed=seed)
    bids = generate_bidbook(n_bids=80, fair_yield=nss.par_yield(10.0), seed=seed)

    written: list[Path] = []
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        cfg_path = out_dir / "config.yaml"
        with cfg_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(
                yaml.safe_dump(
                    {
                        "valuation_date": as_of_date.isoformat(),
                        "default_sample_yield": round(nss.par_yield(5.0), 6),
                        "seed": seed,
                        "universe_size": n,
                    },
                    sort_keys=False,
                )
            )
        written.append(cfg_path)
        written.extend(_write_hand_readable_term_sheets(out_dir))

        uni_path = out_dir / "universe_1k.csv"
        _write_universe_csv(bonds, uni_path)
        written.append(uni_path)

        q_path = out_dir / "quotes.csv"
        _write_quotes_csv(quotes, q_path)
        written.append(q_path)

        c_path = out_dir / "curve_par.csv"
        _write_curve_csv(base_curve, c_path)
        written.append(c_path)

        b_path = out_dir / "bidbook.csv"
        _write_bidbook_csv(bids, b_path)
        written.append(b_path)

        if include_chaos:
            chaos_dir = out_dir / "messy"
            manifest_p = write_chaos_files(bonds, chaos_dir, max_bonds=min(30, len(bonds)))
            written.extend(sorted(chaos_dir.iterdir()))
            _ = manifest_p

    return SimulationBundle(
        seed=seed,
        as_of_date=as_of_date,
        base_curve=base_curve,
        curve_panel=panel,
        bonds=bonds,
        quotes=quotes,
        bids=bids,
        written_files=tuple(written),
    )
