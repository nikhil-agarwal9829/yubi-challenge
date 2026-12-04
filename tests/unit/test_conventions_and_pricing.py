"""Unit tests for conventions, calendars, presets, schedules, and scalar pricing."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from typer.testing import CliRunner

from bondsmith.cli import app
from bondsmith.conventions import (
    BDC_REGISTRY,
    CALENDAR_REGISTRY,
    DAY_COUNT_REGISTRY,
    PRESET_REGISTRY,
)
from bondsmith.domain import (
    AmortisationStep,
    ConventionError,
    CouponStep,
    CouponType,
    TermSheet,
)
from bondsmith.pricing import (
    compute_accrued_interest,
    decimal_price_from_yield,
    price_bond,
    price_tbill,
    solve_ytm,
)
from bondsmith.schedule import generate_schedule


def test_day_count_worked_examples() -> None:
    """Verify every registered day-count convention against hand-checked worked examples."""
    # ACT/365F (ISDA 2006 §4.16(d)): 2024-01-01 to 2024-07-01 = 182 days (includes Feb 29)
    assert DAY_COUNT_REGISTRY.get("ACT/365F").year_fraction(
        date(2024, 1, 1), date(2024, 7, 1)
    ) == pytest.approx(182.0 / 365.0, abs=1e-14)

    # ACT/360 (ISDA 2006 §4.16(e))
    assert DAY_COUNT_REGISTRY.get("ACT/360").year_fraction(
        date(2024, 1, 1), date(2024, 7, 1)
    ) == pytest.approx(182.0 / 360.0, abs=1e-14)

    # 30/360 US (Bond Basis, ISDA 2006 §4.16(f)): Jan 31 -> Mar 31 = 60/360
    assert DAY_COUNT_REGISTRY.get("30/360_US").year_fraction(
        date(2024, 1, 31), date(2024, 3, 31)
    ) == pytest.approx(60.0 / 360.0, abs=1e-14)

    # 30/360 US vs 30/360 US SIA difference on end-of-Feb (2023-02-28 -> 2023-03-31):
    # US Bond Basis: D1=28, D2=31 (D1<30 so D2 stays 31) -> 30 + 3 = 33 days
    assert DAY_COUNT_REGISTRY.get("30/360_US").day_count(date(2023, 2, 28), date(2023, 3, 31)) == 33
    # US SIA: D1 is Feb EOM -> D1=30, then D2=31 & D1>=30 -> D2=30 -> 30 + 0 = 30 days
    assert (
        DAY_COUNT_REGISTRY.get("30/360_US_SIA").day_count(date(2023, 2, 28), date(2023, 3, 31))
        == 30
    )

    # 30E/360 (Eurobond, ISDA 2006 §4.16(g)): Feb 28 -> Mar 31 => D2=30 -> 30 + 2 = 32 days
    assert DAY_COUNT_REGISTRY.get("30E/360").day_count(date(2023, 2, 28), date(2023, 3, 31)) == 32

    # ACT/ACT ISDA (ISDA 2006 §4.16(b)): spans leap 2024 and non-leap 2025
    # 2024-07-01..2025-01-01 = 184/366; 2025-01-01..2025-07-01 = 181/365
    isda = DAY_COUNT_REGISTRY.get("ACT/ACT_ISDA").year_fraction(date(2024, 7, 1), date(2025, 7, 1))
    assert isda == pytest.approx(184.0 / 366.0 + 181.0 / 365.0, abs=1e-14)

    # ACT/ACT ICMA (ICMA Rule 251): semi-annual regular period [2024-01-15, 2024-07-15] (182 days)
    icma = DAY_COUNT_REGISTRY.get("ACT/ACT_ICMA")
    assert icma.year_fraction(
        date(2024, 1, 15),
        date(2024, 7, 15),
        ref_start=date(2024, 1, 15),
        ref_end=date(2024, 7, 15),
        freq=2,
    ) == pytest.approx(0.5, abs=1e-14)
    # 91 days accrued in 182-day semi-annual period -> 0.25
    assert icma.year_fraction(
        date(2024, 1, 15),
        date(2024, 4, 15),
        ref_start=date(2024, 1, 15),
        ref_end=date(2024, 7, 15),
        freq=2,
    ) == pytest.approx(91.0 / (2.0 * 182.0), abs=1e-14)

    # ACT/365L (ISDA 2006 §4.16(d)): annual crossing Feb 29 2024 -> 366 denominator
    assert DAY_COUNT_REGISTRY.get("ACT/365L").year_fraction(
        date(2024, 1, 15), date(2025, 1, 15), freq=1
    ) == pytest.approx(366.0 / 366.0, abs=1e-14)

    with pytest.raises(ConventionError):
        DAY_COUNT_REGISTRY.get("UNKNOWN_DCC")


def test_calendars_bdc_and_indian_presets() -> None:
    """Offline NSE/SIFMA calendars, BDC rules, and Indian market presets load accurately."""
    nse = CALENDAR_REGISTRY.get("IN_NSE")
    sifma = CALENDAR_REGISTRY.get("US_SIFMA")
    # 2026-01-26 is Republic Day (Monday) -> Following shifts to 2026-01-27
    assert not nse.is_business_day(date(2026, 1, 26))
    assert BDC_REGISTRY.get("Following").adjust(date(2026, 1, 26), nse) == date(2026, 1, 27)
    # 2026-05-01 is Maharashtra Day (Friday) -> Preceding shifts to 2026-04-30
    assert BDC_REGISTRY.get("Preceding").adjust(date(2026, 5, 1), nse) == date(2026, 4, 30)
    # 2026-01-31 is Saturday -> ModifiedFollowing cannot cross into Feb -> Preceding 2026-01-30
    assert BDC_REGISTRY.get("ModifiedFollowing").adjust(date(2026, 1, 31), nse) == date(2026, 1, 30)
    # US SIFMA 2026-07-03 Independence Day Observed
    assert not sifma.is_business_day(date(2026, 7, 3))

    gsec = PRESET_REGISTRY.get("IN_GSEC")
    assert gsec.day_count == "30/360_US"
    assert gsec.frequency == 2
    assert gsec.maturity_bdc == "Preceding"

    tbill = PRESET_REGISTRY.get("IN_TBILL")
    assert tbill.day_count == "ACT/365F"
    assert tbill.frequency == 0

    corp = PRESET_REGISTRY.get("IN_CORP_SEBI")
    assert corp.day_count == "ACT/ACT_ICMA"
    assert corp.maturity_bdc == "Preceding"


def test_tbill_stepup_amortising_premium_and_exdiv() -> None:
    """T-bill, step-up, amortising, premium redemption, and ex-dividend all compute cleanly."""
    # T-bill: 91 days remaining, FV=100, Y=6.50% -> P = 100 / (1 + 0.065 * 91 / 365)
    tb = TermSheet(
        bond_id="TB91",
        preset="IN_TBILL",
        coupon_type=CouponType.TBILL_DISCOUNT,
        frequency=0,
        day_count="ACT/365F",
        issue_date=date(2026, 12, 1),
        maturity_date=date(2027, 3, 2),
    )
    tb_res = price_tbill(tb, date(2026, 12, 1), ytm=0.065)
    assert tb_res.clean_price == pytest.approx(100.0 / (1.0 + 0.065 * 91.0 / 365.0), abs=1e-12)
    assert tb_res.accrued_interest == 0.0
    tb_from_p = price_tbill(tb, date(2026, 12, 1), price=tb_res.clean_price)
    assert tb_from_p.ytm == pytest.approx(0.065, abs=1e-12)

    # Step-up coupon bond
    step_bond = TermSheet(
        bond_id="STEP1",
        issue_date=date(2024, 1, 1),
        maturity_date=date(2027, 1, 1),
        coupon_type=CouponType.STEP_UP,
        coupon_rate=0.06,
        frequency=1,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
        coupon_steps=[
            CouponStep(effective_date=date(2024, 1, 1), rate=0.06),
            CouponStep(effective_date=date(2025, 1, 1), rate=0.08),
            CouponStep(effective_date=date(2026, 1, 1), rate=0.10),
        ],
    )
    step_cfs = generate_schedule(step_bond)
    assert [c.coupon_amount for c in step_cfs] == pytest.approx([6.0, 8.0, 10.0], abs=1e-12)

    # Amortising + premium redemption (100 face -> 105 redemption)
    amort = TermSheet(
        bond_id="AMORT1",
        issue_date=date(2024, 1, 1),
        maturity_date=date(2026, 1, 1),
        coupon_type=CouponType.AMORTISING,
        coupon_rate=0.08,
        frequency=1,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
        face_value=100.0,
        redemption_value=105.0,
        amortisation_schedule=[
            AmortisationStep(date=date(2025, 1, 1), principal_pct=0.4),
            AmortisationStep(date=date(2026, 1, 1), principal_pct=0.6),
        ],
    )
    a_cfs = generate_schedule(amort)
    assert a_cfs[0].coupon_amount == pytest.approx(8.0)
    assert a_cfs[0].principal_amount == pytest.approx(42.0)
    assert a_cfs[1].coupon_amount == pytest.approx(4.8)  # 8% on remaining 60 face
    assert a_cfs[1].principal_amount == pytest.approx(63.0)

    # Ex-dividend negative accrued
    ex_bond = TermSheet(
        bond_id="EX1",
        issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1),
        coupon_rate=0.08,
        frequency=1,
        day_count="30/360_US",
        business_day_convention="Unadjusted",
        ex_coupon_days=15,
    )
    acc_ex = compute_accrued_interest(ex_bond, date(2026, 12, 20))
    assert acc_ex < 0.0
    p_ex = price_bond(ex_bond, date(2026, 12, 20), ytm=0.08)
    assert p_ex.clean_price == pytest.approx(p_ex.dirty_price - acc_ex, abs=1e-12)


def test_decimal_oracle_agreement_and_cli_commands(tmp_path: Path) -> None:
    """Decimal oracle matches float64; CLI price, yield, cashflows, and sample run work."""
    bond = TermSheet(
        bond_id="GSEC1",
        preset="IN_GSEC",
        issue_date=date(2023, 8, 14),
        maturity_date=date(2033, 8, 14),
        coupon_rate=0.0718,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Following",
        calendar="IN_NSE",
    )
    settle = date(2026, 12, 4)
    res = price_bond(bond, settle, ytm=0.0705)
    d_clean, d_dirty, d_acc = decimal_price_from_yield(bond, settle, "0.0705")
    assert abs(res.clean_price - float(d_clean)) < 1e-11
    assert abs(res.dirty_price - float(d_dirty)) < 1e-11
    assert abs(res.accrued_interest - float(d_acc)) < 1e-11

    yres = solve_ytm(bond, settle, clean_price=res.clean_price)
    assert yres.ytm == pytest.approx(0.0705, abs=1e-11)

    csv_file = tmp_path / "bond.csv"
    csv_file.write_text(
        "bond_id,coupon_rate,issue_date,maturity_date,frequency,day_count\n"
        "B1,7.5%,2024-01-15,2034-01-15,2,ACT/ACT_ICMA\n",
        encoding="utf-8",
    )
    runner = CliRunner()
    p_out = tmp_path / "price.json"
    r1 = runner.invoke(
        app,
        ["price", str(csv_file), "--yield", "7.2", "--settle", "2026-12-04", "--out", str(p_out)],
    )
    assert r1.exit_code == 0
    priced_json = json.loads(p_out.read_text(encoding="utf-8"))
    assert len(priced_json["results"]) == 1

    r2 = runner.invoke(
        app, ["yield", str(csv_file), "--clean-price", "101.25", "--settle", "2026-12-04"]
    )
    assert r2.exit_code == 0

    r3 = runner.invoke(app, ["cashflows", str(csv_file), "--settle", "2026-12-04"])
    assert r3.exit_code == 0

    # Sample run prices the simulated universe, hand-readable term sheets, and valid chaos rows
    sample_out = tmp_path / "sample_out"
    r4 = runner.invoke(app, ["run", "--skip-tests", "--skip-bench", "--out", str(sample_out)])
    assert r4.exit_code == 0
    sample_res = json.loads((sample_out / "results.json").read_text(encoding="utf-8"))
    assert len(sample_res["results"]) >= 1006
