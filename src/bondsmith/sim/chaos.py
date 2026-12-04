"""Adversarial / messy input file generator ("chaos mode") across all 6 formats."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import openpyxl
import yaml

from bondsmith.domain.models import TermSheet


def _to_excel_serial(d: date) -> int:
    epoch = date(1899, 12, 30)
    return (d - epoch).days


def _indian_number_str(val: float) -> str:
    """Format an integer/round float using Indian comma grouping (e.g. 100000 -> 1,00,000)."""
    whole = round(val)
    s = str(abs(whole))
    if len(s) <= 3:
        out = s
    else:
        last3 = s[-3:]
        rest = s[:-3]
        groups: list[str] = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        groups.reverse()
        out = f"{','.join(groups)},{last3}"
    return f"-{out}" if whole < 0 else out


def _freq_to_label(freq: int) -> str:
    return {
        0: "Zero",
        1: "annual",
        2: "semi-annual",
        4: "quarterly",
        12: "monthly",
    }.get(freq, str(freq))


def _canonical_dict_for_chaos(
    bond: TermSheet,
    idx: int,
    *,
    date_style: str = "dmy_slash",
    coupon_style: str = "percent_str",
    freq_style: str = "text",
    indian_face: bool = False,
) -> dict[str, Any]:
    """Serialize a clean TermSheet into messy column aliases and formats."""
    if date_style == "dmy_slash":
        iss_str: Any = bond.issue_date.strftime("%d/%m/%Y")
        mat_str: Any = bond.maturity_date.strftime("%d/%m/%Y")
    elif date_style == "dmy_mon":
        iss_str = bond.issue_date.strftime("%d-%b-%Y")
        mat_str = bond.maturity_date.strftime("%d-%b-%Y")
    elif date_style == "excel":
        iss_str = _to_excel_serial(bond.issue_date)
        mat_str = _to_excel_serial(bond.maturity_date)
    else:
        iss_str = bond.issue_date.isoformat()
        mat_str = bond.maturity_date.isoformat()

    cpn_raw = float(bond.coupon_rate or 0.0)
    if coupon_style == "percent_str":
        cpn_val: Any = f"{cpn_raw * 100:.4f}%"
    elif coupon_style == "bare_percent":
        cpn_val = round(cpn_raw * 100.0, 6)
    else:
        cpn_val = round(cpn_raw, 8)

    fv_val: Any = _indian_number_str(bond.face_value) if indian_face else bond.face_value
    fq_val: Any = _freq_to_label(bond.frequency) if freq_style == "text" else bond.frequency

    row: dict[str, Any] = {
        "Security_ID": bond.bond_id,
        "ISIN_Code": bond.isin or "",
        "Obligor": bond.issuer or "",
        "Crisil_Rating": bond.rating or "",
        "CCY": bond.currency,
        "Asset_Class": bond.instrument_type.value,
        "Par_Value": fv_val,
        "Iss_Dt": iss_str,
        "Mat_Dt": mat_str,
        "Coupon_Type": bond.coupon_type.value,
        "Cpn": cpn_val,
        "Pay_Freq": fq_val,
        "Basis": bond.day_count,
        "BDC": bond.business_day_convention,
        "Holiday_Cal": bond.calendar,
        "EOM": "true" if bond.end_of_month else "false",
        # Extra unknown fields -> ignored_fields & passthrough
        "desk_owner": f"DESK_{idx % 4}",
        "internal_blotter_ref": f"BLT-{1000 + idx}",
    }
    if bond.preset:
        row["Market_Preset"] = bond.preset
    if bond.first_coupon_date is not None:
        row["first_coupon_date"] = bond.first_coupon_date.isoformat()
    if bond.penultimate_coupon_date is not None:
        row["penultimate_coupon_date"] = bond.penultimate_coupon_date.isoformat()
    if bond.redemption_value is not None:
        row["redemption_value"] = bond.redemption_value
    if bond.coupon_steps:
        row["coupon_steps"] = json.dumps(
            [
                {"effective_date": s.effective_date.isoformat(), "rate": s.rate}
                for s in bond.coupon_steps
            ]
        )
    if bond.amortisation_schedule:
        row["amortisation_schedule"] = json.dumps(
            [
                {"date": a.date.isoformat(), "principal_pct": a.principal_pct}
                for a in bond.amortisation_schedule
            ]
        )
    return row


def _invalid_chaos_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return 3 deliberately malformed rows and their manifest expectations."""
    bad_rows: list[dict[str, Any]] = [
        {
            "Security_ID": "CHAOS_BAD_MISSING_CPN",
            "ISIN_Code": "IN0000BAD001",
            "Obligor": "Bad Missing Cpn Co",
            "Crisil_Rating": "AA",
            "CCY": "INR",
            "Asset_Class": "fixed_rate",
            "Par_Value": 100.0,
            "Iss_Dt": "15/01/2025",
            "Mat_Dt": "15/01/2030",
            "Coupon_Type": "fixed",
            "Cpn": "",
            "Pay_Freq": "semi-annual",
            "Basis": "ACT/365F",
            "BDC": "Following",
            "Holiday_Cal": "WeekendsOnly",
            "EOM": "false",
            "desk_owner": "DESK_ERR",
            "internal_blotter_ref": "BLT-ERR1",
        },
        {
            "Security_ID": "CHAOS_BAD_CPN_OOB",
            "ISIN_Code": "IN0000BAD002",
            "Obligor": "Bad OOB Cpn Co",
            "Crisil_Rating": "A",
            "CCY": "INR",
            "Asset_Class": "fixed_rate",
            "Par_Value": 100.0,
            "Iss_Dt": "15/01/2025",
            "Mat_Dt": "15/01/2030",
            "Coupon_Type": "fixed",
            "Cpn": "95.00%",
            "Pay_Freq": "semi-annual",
            "Basis": "ACT/365F",
            "BDC": "Following",
            "Holiday_Cal": "WeekendsOnly",
            "EOM": "false",
            "desk_owner": "DESK_ERR",
            "internal_blotter_ref": "BLT-ERR2",
        },
        {
            "Security_ID": "CHAOS_BAD_DATES",
            "ISIN_Code": "IN0000BAD003",
            "Obligor": "Bad Dates Co",
            "Crisil_Rating": "BBB",
            "CCY": "INR",
            "Asset_Class": "fixed_rate",
            "Par_Value": 100.0,
            "Iss_Dt": "15/01/2030",
            "Mat_Dt": "15/01/2025",
            "Coupon_Type": "fixed",
            "Cpn": "7.50%",
            "Pay_Freq": "semi-annual",
            "Basis": "ACT/365F",
            "BDC": "Following",
            "Holiday_Cal": "WeekendsOnly",
            "EOM": "false",
            "desk_owner": "DESK_ERR",
            "internal_blotter_ref": "BLT-ERR3",
        },
    ]
    specs = [
        {"bond_id": "CHAOS_BAD_MISSING_CPN", "expected_reason_substr": "missing coupon_rate"},
        {"bond_id": "CHAOS_BAD_CPN_OOB", "expected_reason_substr": "coupon_rate out of bounds"},
        {"bond_id": "CHAOS_BAD_DATES", "expected_reason_substr": "maturity_date"},
    ]
    return bad_rows, specs


def write_chaos_files(
    bonds: Sequence[TermSheet],
    out_dir: Path,
    *,
    max_bonds: int = 30,
) -> Path:
    """Write chaotic representations of `bonds[:max_bonds]` across all 6 ingestion formats."""
    out_dir.mkdir(parents=True, exist_ok=True)
    subset = list(bonds[:max_bonds])
    bad_rows, bad_specs = _invalid_chaos_rows()

    base_cols = [
        "Security_ID",
        "ISIN_Code",
        "Obligor",
        "Crisil_Rating",
        "CCY",
        "Asset_Class",
        "Market_Preset",
        "Par_Value",
        "Iss_Dt",
        "Mat_Dt",
        "first_coupon_date",
        "penultimate_coupon_date",
        "redemption_value",
        "Coupon_Type",
        "Cpn",
        "Pay_Freq",
        "Basis",
        "BDC",
        "Holiday_Cal",
        "EOM",
        "coupon_steps",
        "amortisation_schedule",
        "desk_owner",
        "internal_blotter_ref",
    ]
    # Deterministically shuffled header order
    shuffled_cols = [
        "Cpn",
        "Mat_Dt",
        "Security_ID",
        "desk_owner",
        "Basis",
        "Pay_Freq",
        "Iss_Dt",
        "Par_Value",
        "Coupon_Type",
        "BDC",
        "Holiday_Cal",
        "CCY",
        "EOM",
        "Crisil_Rating",
        "Obligor",
        "ISIN_Code",
        "Asset_Class",
        "Market_Preset",
        "first_coupon_date",
        "penultimate_coupon_date",
        "redemption_value",
        "coupon_steps",
        "amortisation_schedule",
        "internal_blotter_ref",
    ]
    assert set(shuffled_cols) == set(base_cols)

    files_written: dict[str, str] = {}

    # 1. CSV with UTF-8 BOM, percent strings, DD/MM/YYYY, shuffled columns + 3 invalid rows
    csv_rows = [
        _canonical_dict_for_chaos(
            b, i, date_style="dmy_slash", coupon_style="percent_str", freq_style="text"
        )
        for i, b in enumerate(subset)
    ] + bad_rows
    csv_path = out_dir / "bonds_chaos.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="\n") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=shuffled_cols,
            extrasaction="ignore",
            restval="",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(csv_rows)
    files_written["csv_bom"] = csv_path.name

    # 2. Semicolon-delimited CSV with DD-Mon-YYYY & bare percent
    semi_rows = [
        _canonical_dict_for_chaos(
            b, i, date_style="dmy_mon", coupon_style="bare_percent", freq_style="text"
        )
        for i, b in enumerate(subset)
    ] + bad_rows
    semi_path = out_dir / "bonds_chaos_semi.csv"
    with semi_path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=shuffled_cols,
            delimiter=";",
            extrasaction="ignore",
            restval="",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(semi_rows)
    files_written["csv_semicolon"] = semi_path.name

    # 3. TSV with decimal rates + ISO dates
    tsv_rows = [
        _canonical_dict_for_chaos(b, i, date_style="iso", coupon_style="decimal", freq_style="int")
        for i, b in enumerate(subset)
    ] + bad_rows
    tsv_path = out_dir / "bonds_chaos.tsv"
    with tsv_path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=shuffled_cols,
            delimiter="\t",
            extrasaction="ignore",
            restval="",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(tsv_rows)
    files_written["tsv"] = tsv_path.name

    # 4. Nested JSON envelope
    json_path = out_dir / "bonds_chaos.json"
    json_payload = {"bonds": csv_rows}
    with json_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(json_payload, indent=2) + "\n")
    files_written["json_envelope"] = json_path.name

    # 5. JSONL streaming format
    jsonl_path = out_dir / "bonds_chaos.jsonl"
    with jsonl_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("".join(json.dumps(r) + "\n" for r in csv_rows))
    files_written["jsonl"] = jsonl_path.name

    # 6. YAML format
    yaml_path = out_dir / "bonds_chaos.yaml"
    with yaml_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(yaml.safe_dump(csv_rows, sort_keys=False))
    files_written["yaml"] = yaml_path.name

    # 7. XLSX with Excel serial dates
    xlsx_rows = [
        _canonical_dict_for_chaos(
            b, i, date_style="excel", coupon_style="percent_str", freq_style="text"
        )
        for i, b in enumerate(subset)
    ] + bad_rows
    xlsx_path = out_dir / "bonds_chaos.xlsx"
    wb = openpyxl.Workbook()
    wb.properties.created = datetime(2026, 12, 4, 0, 0, 0)
    wb.properties.modified = datetime(2026, 12, 4, 0, 0, 0)
    ws = wb.active
    assert ws is not None
    ws.title = "TermSheets"
    ws.append(shuffled_cols)
    for row in xlsx_rows:
        ws.append([row.get(col, "") for col in shuffled_cols])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    buf.seek(0)
    with (
        zipfile.ZipFile(buf, "r") as zin,
        zipfile.ZipFile(xlsx_path, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in sorted(zin.infolist(), key=lambda x: x.filename):
            raw_bytes = zin.read(info.filename)
            if info.filename == "docProps/core.xml":
                xml_str = raw_bytes.decode("utf-8")
                xml_str = re.sub(
                    r"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:(?:created|modified)>)",
                    r"\g<1>2026-12-04T00:00:00Z\g<2>",
                    xml_str,
                )
                raw_bytes = xml_str.encode("utf-8")
            fixed_info = zipfile.ZipInfo(filename=info.filename, date_time=(2026, 12, 4, 0, 0, 0))
            fixed_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(fixed_info, raw_bytes)
    files_written["xlsx"] = xlsx_path.name

    # Write manifest documenting valid bond_ids, invalid rows, and ignored unknown columns
    manifest = {
        "valid_count": len(subset),
        "valid_bond_ids": [b.bond_id for b in subset],
        "invalid_count": len(bad_specs),
        "invalid_rows": bad_specs,
        "ignored_columns": ["desk_owner", "internal_blotter_ref"],
        "crlf_files": [],
        "files": files_written,
    }
    manifest_path = out_dir / "manifest.json"
    with manifest_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(manifest, indent=2) + "\n")
    return manifest_path
