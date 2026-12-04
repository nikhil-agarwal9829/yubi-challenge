"""Comprehensive tests for schema-tolerant multi-format ingestion."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import openpyxl
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.domain import IngestionError, RecordKind
from bondsmith.ingest import ingest_file, iter_ingest_chunks


def _write_sample_xlsx(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(
        [
            "ISIN",
            "Coupon (%)",
            "Issue Date",
            "Maturity Date",
            "Pay Freq",
            "Accrual Basis",
            "CustomJunk",
        ]
    )
    ws.append(["INE001A01010", "7.50%", "15-03-2024", "15-03-2034", "Semi-Annual", "ACT/365F", "x"])
    ws.append(["INE002B02020", 0.082, 45366, "2030-06-01", "Annual", "30E/360", "y"])
    wb.save(path)


def test_ingest_all_supported_formats(tmp_path: Path) -> None:
    """CSV, semicolon CSV, TSV+BOM, JSON envelope, JSONL, YAML, and XLSX all ingest cleanly."""
    # 1. Semicolon CSV with Indian numbers and extra junk column
    semi_csv = tmp_path / "bonds_semi.csv"
    semi_csv.write_text(
        "bond_id;CPN (%);Face Value [INR];Issue Date;Maturity;junk_col\n"
        "B001;8.25%;₹1,00,000;15-03-2024;15-03-2034;ignore_me\n",
        encoding="utf-8",
    )
    b_semi = ingest_file(semi_csv)
    assert b_semi.report.format_detected == "csv"
    assert b_semi.report.rows_accepted == 1
    assert b_semi.term_sheets[0].coupon_rate == pytest.approx(0.0825)
    assert b_semi.term_sheets[0].face_value == pytest.approx(100_000.0)
    assert b_semi.term_sheets[0].passthrough == {"junk_col": "ignore_me"}
    assert "junk_col" in b_semi.report.ignored_fields
    # Every applied default must appear as a per-row warning
    assert any("Row 1 (B001): applied default" in w for w in b_semi.report.warnings)

    # 2. TSV with UTF-8 BOM
    tsv_file = tmp_path / "bonds.tsv"
    tsv_file.write_text(
        "\ufeffsec_id\tcoupon_pct\tissue_dt\tmat_date\tfreq\nB002\t750bp\t20240115\t20340115\tQ\n",
        encoding="utf-8",
    )
    b_tsv = ingest_file(tsv_file)
    assert b_tsv.report.format_detected == "tsv"
    assert b_tsv.term_sheets[0].coupon_rate == pytest.approx(0.075)
    assert b_tsv.term_sheets[0].frequency == 4

    # 3. JSON envelope {"bonds": [...]}
    json_file = tmp_path / "bonds.json"
    json_file.write_text(
        json.dumps(
            {
                "bonds": [
                    {
                        "bond_id": "B003",
                        "coupon": "6.5%",
                        "issue_date": "2023-05-01",
                        "maturity_date": "2028-05-01",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    b_json = ingest_file(json_file)
    assert b_json.report.format_detected == "json"
    assert b_json.term_sheets[0].issue_date == date(2023, 5, 1)

    # 4. JSONL with one corrupt line quarantined without crashing
    jsonl_file = tmp_path / "bonds.jsonl"
    jsonl_file.write_text(
        '{"bond_id":"B004","coupon":7.1,"issue_date":"2024-01-01","maturity_date":"2029-01-01"}\n'
        "{corrupt json line\n",
        encoding="utf-8",
    )
    b_jsonl = ingest_file(jsonl_file)
    assert b_jsonl.report.rows_read == 2
    assert b_jsonl.report.rows_accepted == 1
    assert b_jsonl.report.rows_quarantined == 1
    assert b_jsonl.report.quarantined_rows[0].stage == "read"

    # 5. YAML
    yaml_file = tmp_path / "bonds.yaml"
    yaml_file.write_text(
        yaml.safe_dump(
            [
                {
                    "bond_id": "B005",
                    "coupon": 0.08,
                    "issue_date": "2024-02-01",
                    "maturity_date": "2034-02-01",
                    "preset": "IN_GSEC",
                }
            ]
        ),
        encoding="utf-8",
    )
    b_yaml = ingest_file(yaml_file)
    assert b_yaml.report.format_detected == "yaml"
    assert b_yaml.term_sheets[0].calendar == "IN_NSE"

    # CSV with literal BDC='None' must map to 'Unadjusted' rather than being skipped as blank
    bdc_none_csv = tmp_path / "bdc_none.csv"
    bdc_none_csv.write_text(
        "bond_id,coupon_rate,issue_date,maturity_date,business_day_convention\n"
        "BDC1,7.0%,2024-01-01,2030-01-01,None\n",
        encoding="utf-8",
    )
    b_bdc = ingest_file(bdc_none_csv)
    assert b_bdc.term_sheets[0].business_day_convention == "Unadjusted"

    # 6. XLSX
    xlsx_file = tmp_path / "bonds.xlsx"
    _write_sample_xlsx(xlsx_file)
    b_xlsx = ingest_file(xlsx_file)
    assert b_xlsx.report.format_detected == "xlsx"
    assert b_xlsx.report.rows_accepted == 2
    assert b_xlsx.term_sheets[1].issue_date == date(2024, 3, 15)


def test_quarantine_missing_required_and_duplicates(tmp_path: Path) -> None:
    """Missing coupon_rate/issue_date/maturity_date quarantine with exact reasons."""
    csv_file = tmp_path / "bad_and_dup.csv"
    csv_file.write_text(
        "bond_id,coupon_rate,issue_date,maturity_date\n"
        "GOOD1,7.5%,2024-01-01,2034-01-01\n"
        "GOOD1,7.5%,2024-01-01,2034-01-01\n"
        "NOCPN,,2024-01-01,2034-01-01\n"
        "NOISS,7.5%,,2034-01-01\n"
        "NOMAT,7.5%,2024-01-01,\n"
        "BADORDER,7.5%,2034-01-01,2024-01-01\n",
        encoding="utf-8",
    )
    bundle = ingest_file(csv_file)
    rep = bundle.report
    assert rep.rows_read == 6
    assert rep.rows_accepted == 2
    assert rep.rows_quarantined == 4
    assert rep.duplicate_bond_ids == ["GOOD1"]

    reasons_by_row = {q.row_number: q.reasons for q in rep.quarantined_rows}
    assert reasons_by_row[3] == ["missing coupon_rate"]
    assert reasons_by_row[4] == ["missing issue_date"]
    assert reasons_by_row[5] == ["missing maturity_date"]
    assert any("maturity_date" in r for r in reasons_by_row[6])


def test_record_kind_detection_variants(tmp_path: Path) -> None:
    """Pipeline classifies quote, curve_point, bid, and term_sheet+quote records."""
    curve_csv = tmp_path / "curve.csv"
    curve_csv.write_text(
        "as_of_date,tenor,par_yield\n2026-12-04,1Y,6.85%\n2026-12-04,10Y,7.15%\n",
        encoding="utf-8",
    )
    c_bundle = ingest_file(curve_csv)
    assert c_bundle.report.record_kind == RecordKind.CURVE_POINT
    assert len(c_bundle.curve_points) == 2

    bid_csv = tmp_path / "bids.csv"
    bid_csv.write_text(
        "investor_id,bid_yield,quantity\nINV_A,7.12%,250\nINV_B,7.15%,400\n",
        encoding="utf-8",
    )
    b_bundle = ingest_file(bid_csv)
    assert b_bundle.report.record_kind == RecordKind.BID
    assert len(b_bundle.bids) == 2

    combo_csv = tmp_path / "combo.csv"
    combo_csv.write_text(
        "bond_id,coupon,issue_date,maturity_date,clean_price,settlement_date\n"
        "C1,7.2%,2024-01-01,2034-01-01,100.5,2026-12-04\n",
        encoding="utf-8",
    )
    cb = ingest_file(combo_csv)
    assert cb.report.record_kind == RecordKind.TERM_SHEET_AND_QUOTE
    assert len(cb.term_sheets) == 1 and len(cb.quotes) == 1


def test_empty_header_only_and_unsupported_files(tmp_path: Path) -> None:
    """Empty and header-only CSVs produce clean reports; unsupported extensions fail typed."""
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("", encoding="utf-8")
    b_empty = ingest_file(empty_csv)
    assert b_empty.report.rows_read == 0
    assert b_empty.report.rows_accepted == 0

    hdr_csv = tmp_path / "header_only.csv"
    hdr_csv.write_text("bond_id,coupon_rate,issue_date,maturity_date\n", encoding="utf-8")
    b_hdr = ingest_file(hdr_csv)
    assert b_hdr.report.rows_read == 0
    assert b_hdr.report.column_mapping["bond_id"] == "bond_id"

    bad_bin = tmp_path / "bad.bin"
    bad_bin.write_bytes(b"\x00\xff\xfe\xfa\x01\x02")
    with pytest.raises(IngestionError):
        ingest_file(bad_bin)


def test_chunked_streaming_csv(tmp_path: Path) -> None:
    """Streaming reader yields bounded chunks without loading all rows at once."""
    big_csv = tmp_path / "stream.csv"
    lines = ["bond_id,coupon_rate,issue_date,maturity_date"] + [
        f"S{i:04d},7.25%,2024-01-01,2034-01-01" for i in range(55)
    ]
    big_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    chunk_iter, ctx = iter_ingest_chunks(big_csv, chunk_size=20)
    chunk_sizes = [len(chunk.term_sheets) for chunk in chunk_iter]
    assert chunk_sizes == [20, 20, 15]
    rep = ctx.build_report()
    assert rep.rows_read == 55
    assert rep.rows_accepted == 55


def test_cli_ingest_command(tmp_path: Path) -> None:
    """`bondsmith ingest` writes report JSON and optional canonical bundle JSON."""
    src_csv = tmp_path / "input.csv"
    src_csv.write_text(
        "bond_id,coupon_rate,issue_date,maturity_date\nB1,7.5%,2024-01-01,2034-01-01\n",
        encoding="utf-8",
    )
    rep_path = tmp_path / "report.json"
    out_path = tmp_path / "bundle.json"

    runner = CliRunner()
    res = runner.invoke(
        app, ["ingest", str(src_csv), "--report", str(rep_path), "--out", str(out_path)]
    )
    assert res.exit_code == 0
    assert rep_path.is_file()
    assert out_path.is_file()
    rep_json = json.loads(rep_path.read_text(encoding="utf-8"))
    assert rep_json["rows_accepted"] == 1


@given(
    headers=st.lists(
        st.text(
            alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters='\r\n,"'),
            min_size=1,
            max_size=20,
        ),
        min_size=1,
        max_size=6,
        unique=True,
    ),
    row_vals=st.lists(
        st.text(
            alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters='\r\n,"'),
            min_size=0,
            max_size=20,
        ),
        min_size=1,
        max_size=6,
    ),
)
def test_fuzz_arbitrary_headers_and_cells_never_crash(
    tmp_path_factory: pytest.TempPathFactory,
    headers: list[str],
    row_vals: list[str],
) -> None:
    """Hypothesis fuzzing of arbitrary CSV headers and cells never raises untyped exceptions."""
    tmp = tmp_path_factory.mktemp("fuzz_ingest")
    csv_path = tmp / "fuzz.csv"
    padded = (row_vals + [""] * len(headers))[: len(headers)]
    csv_path.write_text(",".join(headers) + "\n" + ",".join(padded) + "\n", encoding="utf-8")

    bundle = ingest_file(csv_path)
    assert bundle.report.rows_read <= 1
    assert bundle.report.rows_accepted + bundle.report.rows_quarantined == bundle.report.rows_read
