"""Unit tests for domain validation, settlement resolution, normalisers, and alias mapping."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError as PydanticValidationError

from bondsmith.domain import (
    Bid,
    CouponType,
    CurvePoint,
    Quote,
    TermSheet,
    ValuationDateError,
    resolve_settlement_date,
)
from bondsmith.ingest import (
    load_aliases,
    map_headers,
    normalise_bdc,
    normalise_boolean,
    normalise_coupon_type,
    normalise_date,
    normalise_day_count,
    normalise_frequency,
    normalise_header,
    normalise_number,
    normalise_rate,
    normalise_tenor,
)


def test_normalise_header_variants() -> None:
    """Headers strip BOM/units/brackets and convert camelCase/punctuation to snake_case."""
    assert normalise_header("\ufeffCoupon (%)") == "coupon"
    assert normalise_header("Face Value [INR]") == "face_value"
    assert normalise_header("MaturityDate") == "maturity_date"
    assert normalise_header("  YLD-YTM.Mid (bps) ") == "yld_ytm_mid"


def test_normalise_number_indian_and_currency() -> None:
    """Numbers handle currency symbols, Indian lakh/crore grouping, and reject NaN/inf."""
    assert normalise_number("₹1,00,000.50") == pytest.approx(100_000.50)
    assert normalise_number("Rs. 12,34,56,789") == pytest.approx(123_456_789.0)
    assert normalise_number("$1,250.75") == pytest.approx(1250.75)
    assert normalise_number("10 lakh") == pytest.approx(1_000_000.0)
    assert normalise_number("1.5 crore") == pytest.approx(15_000_000.0)
    assert normalise_number("  ") is None
    with pytest.raises(ValueError):
        normalise_number(float("nan"))
    with pytest.raises(ValueError):
        normalise_number(float("inf"))


@pytest.mark.parametrize(
    ("raw", "unit", "expected"),
    [
        ("8.25%", "auto", 0.0825),
        ("825bp", "auto", 0.0825),
        ("825 bps", "auto", 0.0825),
        ("8.25", "auto", 0.0825),
        (0.0825, "auto", 0.0825),
        (0.5, "percent", 0.005),
        (50, "bps", 0.005),
        (8.25, "decimal", 8.25),
    ],
)
def test_normalise_rate(raw: object, unit: str, expected: float) -> None:
    """Rates normalise %, bp, and numeric values consistently."""
    val, _, _ = normalise_rate(raw, rate_unit=unit)  # type: ignore[arg-type]
    assert val == pytest.approx(expected, abs=1e-12)


def test_normalise_date_formats_and_ambiguity() -> None:
    """Dates handle ISO, DMY, MDY, Mon-YYYY, YYYYMMDD, Excel serials, and flag ambiguity."""
    assert normalise_date("2026-12-04")[0] == date(2026, 12, 4)
    assert normalise_date("24-07-2023")[0] == date(2023, 7, 24)
    assert normalise_date("24/07/2023")[0] == date(2023, 7, 24)
    assert normalise_date("15-Mar-2024")[0] == date(2024, 3, 15)
    assert normalise_date("20240315")[0] == date(2024, 3, 15)
    assert normalise_date(20240315)[0] == date(2024, 3, 15)
    # Excel serial 45366 == 2024-03-15
    assert normalise_date(45366)[0] == date(2024, 3, 15)

    dt_dmy, _, amb_dmy = normalise_date("04/07/2026", dayfirst=True)
    dt_mdy, _, amb_mdy = normalise_date("04/07/2026", dayfirst=False)
    assert dt_dmy == date(2026, 7, 4)
    assert dt_mdy == date(2026, 4, 7)
    assert amb_dmy is True and amb_mdy is True


def test_normalise_enums_and_tenor() -> None:
    """Frequency, day-count, BDC, coupon type, boolean, and tenors normalise cleanly."""
    assert normalise_frequency("Semi-Annual") == 2
    assert normalise_frequency("Q") == 4
    assert normalise_frequency("Monthly") == 12
    assert normalise_frequency("Annual") == 1
    assert normalise_frequency("Zero") == 0
    assert normalise_frequency("None") == 0

    assert normalise_day_count("Actual/Actual (ICMA)") == "ACT/ACT_ICMA"
    assert normalise_day_count("ACT/ACT ISMA") == "ACT/ACT_ICMA"
    assert normalise_day_count("Actual/Actual (ISDA)") == "ACT/ACT_ISDA"
    assert normalise_day_count("ACT/365 Fixed") == "ACT/365F"
    assert normalise_day_count("A/365F") == "ACT/365F"
    assert normalise_day_count("30/360") == "30/360_US"
    assert normalise_day_count("30E/360") == "30E/360"
    assert normalise_day_count("ACT/360") == "ACT/360"

    assert normalise_bdc("MF") == "ModifiedFollowing"
    assert normalise_bdc("Following") == "Following"
    assert normalise_bdc("P") == "Preceding"
    assert normalise_bdc("None") == "Unadjusted"

    assert normalise_coupon_type("Step-Up") == "step_up"
    assert normalise_boolean("yes") is True
    assert normalise_boolean("0") is False
    assert normalise_tenor("6M") == pytest.approx(0.5)
    assert normalise_tenor("10Y") == pytest.approx(10.0)


def test_alias_table_and_fuzzy_suggestions() -> None:
    """Aliases map Bloomberg/Refinitiv/NSE headers; unknown headers only get suggestions."""
    lookup, canonicals = load_aliases()
    assert "bond_id" in canonicals
    assert lookup["yld_ytm_mid"] == "yield_rate"
    assert lookup["day_cnt_des"] == "day_count"

    res = map_headers(["SECURITY_ID", "CPN (%)", "MATURITY", "issue", "coupon_rat", "desk_tag"])
    assert res.column_mapping == {
        "SECURITY_ID": "bond_id",
        "CPN (%)": "coupon_rate",
        "MATURITY": "maturity_date",
        "issue": "issue_date",
    }
    assert res.ignored_fields == ["coupon_rat", "desk_tag"]
    # Fuzzy suggestion offered only when score >= 75.0 without auto-applying
    assert res.suggested_mappings["coupon_rat"][0] == "coupon_rate"
    assert res.suggested_mappings["coupon_rat"][1] >= 75.0
    assert "desk_tag" not in res.suggested_mappings
    assert "coupon_rat" not in res.column_mapping

    # Unmapped near-miss 'issue_dt_custom' still gets suggested as issue_date
    res2 = map_headers(["issue_dt_custom"])
    assert res2.ignored_fields == ["issue_dt_custom"]
    assert res2.suggested_mappings["issue_dt_custom"][0] == "issue_date"


def test_settlement_resolution_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settlement resolution strictly follows priority chain and bans date.today()."""
    d_q = date(2026, 12, 10)
    d_t = date(2026, 12, 8)
    d_cli = date(2026, 12, 5)
    d_cfg = date(2026, 12, 1)

    assert (
        resolve_settlement_date(
            quote_settlement_date=d_q,
            trade_date=d_t,
            settlement_days=1,
            cli_valuation_date=d_cli,
            config_valuation_date=d_cfg,
        )
        == d_q
    )
    assert resolve_settlement_date(
        trade_date=d_t,
        settlement_days=2,
        cli_valuation_date=d_cli,
        config_valuation_date=d_cfg,
    ) == date(2026, 12, 10)
    assert resolve_settlement_date(cli_valuation_date=d_cli, config_valuation_date=d_cfg) == d_cli

    monkeypatch.setenv("BONDSMITH_VALUATION_DATE", "2026-12-06")
    assert resolve_settlement_date(config_valuation_date=d_cfg) == date(2026, 12, 6)

    monkeypatch.delenv("BONDSMITH_VALUATION_DATE")
    assert resolve_settlement_date(config_valuation_date=d_cfg) == d_cfg

    with pytest.raises(ValuationDateError):
        resolve_settlement_date()


def test_domain_models_cross_field_rules() -> None:
    """TermSheet enforces no coupon_rate default for coupon-bearing bonds and finite values."""
    with pytest.raises(PydanticValidationError, match="missing coupon_rate"):
        TermSheet(
            bond_id="B1",
            issue_date=date(2024, 1, 1),
            maturity_date=date(2034, 1, 1),
            coupon_type=CouponType.FIXED,
        )

    # Zero coupon permits omitted coupon_rate -> 0.0 when frequency=0
    zcb = TermSheet(
        bond_id="Z1",
        issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1),
        coupon_type=CouponType.ZERO,
        frequency=0,
    )
    assert zcb.coupon_rate == 0.0
    assert zcb.dated_date == zcb.issue_date
    assert zcb.redemption_value == zcb.face_value

    with pytest.raises(PydanticValidationError):
        Quote(bond_id="B1")  # no price/yield/spread

    with pytest.raises(PydanticValidationError):
        CurvePoint(as_of_date=date(2026, 12, 4), tenor_years=1.0)

    with pytest.raises(PydanticValidationError):
        Bid(investor_id="INV1", quantity=100.0)
