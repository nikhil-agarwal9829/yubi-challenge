"""Seeded synthetic bond universe generator across presets, stubs, EOM, and coupon types."""

from __future__ import annotations

import calendar as py_cal
from datetime import date, timedelta

import numpy as np

from bondsmith.conventions.day_count import add_months
from bondsmith.domain.enums import CouponType, InstrumentType
from bondsmith.domain.models import AmortisationStep, CouponStep, TermSheet
from bondsmith.sim.nss_base import DEFAULT_VALUATION_DATE

_RATINGS_CORP = ("AAA", "AA+", "AA", "AA-", "A+", "A", "BBB")
_SECTORS = ("BFSI", "Energy", "Infrastructure", "Manufacturing", "Power", "Telecom")
_ISSUERS = (
    "HUDCO Ltd",
    "PFC Finance",
    "REC Limited",
    "NABARD",
    "HDFC Bank",
    "NTPC Ltd",
    "Reliance Ind",
    "Larsen & Toubro",
)


def _month_end_date(year: int, month: int) -> date:
    return date(year, month, py_cal.monthrange(year, month)[1])


def generate_universe(
    n: int = 1000,
    *,
    seed: int = 42,
    as_of_date: date = DEFAULT_VALUATION_DATE,
) -> list[TermSheet]:
    """Generate N valid synthetic bonds across presets, coupon structures, stubs, and leap/EOM."""
    rng = np.random.Generator(np.random.PCG64(seed))
    bonds: list[TermSheet] = []

    presets_weighted = (
        "IN_GSEC",
        "IN_GSEC",
        "IN_GSEC",
        "IN_CORP_SEBI",
        "IN_CORP_SEBI",
        "IN_CORP_SEBI",
        "IN_TBILL",
        "US_TSY",
        "EUROBOND",
    )

    for idx in range(n):
        preset = presets_weighted[idx % len(presets_weighted)]
        bond_id = f"BOND-{idx:05d}"

        if preset == "IN_TBILL":
            tenor_days = int(rng.choice([91, 182, 364]))
            offset = int(rng.integers(5, max(10, tenor_days - 10)))
            issue = as_of_date - timedelta(days=offset)
            mat = issue + timedelta(days=tenor_days)
            bonds.append(
                TermSheet(
                    bond_id=bond_id,
                    isin=f"IN002026{idx:04d}"[:12],
                    name=f"GOI {tenor_days}D TBILL {mat.isoformat()}",
                    issuer="Government of India",
                    sector="Sovereign",
                    rating="SOV",
                    currency="INR",
                    market="IN",
                    instrument_type=InstrumentType.TBILL,
                    preset="IN_TBILL",
                    face_value=100.0,
                    issue_date=issue,
                    maturity_date=mat,
                    coupon_type=CouponType.TBILL_DISCOUNT,
                    coupon_rate=0.0,
                    frequency=0,
                    day_count="ACT/365F",
                    business_day_convention="Preceding",
                    calendar="IN_NSE",
                    settlement_days=1,
                )
            )
            continue

        # Coupon-bearing & exotic structures
        years = int(rng.choice([2, 3, 5, 7, 10, 15, 20, 30]))
        months_back = int(rng.integers(3, 36))
        raw_issue = add_months(as_of_date, -months_back)
        eom = bool(idx % 5 == 0)

        # Deliberately include Feb 29 leap dates and EOM dates
        if idx % 20 == 0:
            issue = date(2024, 2, 29)
            mat = date(2024 + years, 2, 29 if py_cal.isleap(2024 + years) else 28)
            eom = True
        elif eom:
            issue = _month_end_date(raw_issue.year, raw_issue.month)
            mat = _month_end_date(issue.year + years, issue.month)
        else:
            issue = raw_issue
            mat = add_months(issue, years * 12)

        if mat <= as_of_date:
            mat = add_months(as_of_date, years * 12)

        first_cpn: date | None = None
        pen_cpn: date | None = None
        if preset == "IN_GSEC":
            inst_type = InstrumentType.GSEC
            freq = 2
            dcc = "30/360_US"
            bdc = "Following"
            cal_name = "IN_NSE"
            ccy = "INR"
            mkt = "IN"
            issuer = "Government of India"
            sector = "Sovereign"
            rating = "SOV"
            rec_days: int | None = 1
        elif preset == "IN_CORP_SEBI":
            inst_type = InstrumentType.CORP_BOND
            freq = int(rng.choice([1, 2, 4]))
            dcc = "ACT/ACT_ICMA" if idx % 3 != 0 else "ACT/365L"
            bdc = "Following"
            cal_name = "IN_NSE"
            ccy = "INR"
            mkt = "IN"
            issuer = _ISSUERS[idx % len(_ISSUERS)]
            sector = _SECTORS[idx % len(_SECTORS)]
            rating = _RATINGS_CORP[idx % len(_RATINGS_CORP)]
            rec_days = 15
        elif preset == "US_TSY":
            inst_type = InstrumentType.GSEC
            freq = 2
            dcc = "ACT/ACT_ICMA"
            bdc = "Following"
            cal_name = "US_SIFMA"
            ccy = "USD"
            mkt = "US"
            issuer = "US Treasury"
            sector = "Sovereign"
            rating = "AAA"
            rec_days = None
        else:  # EUROBOND
            inst_type = InstrumentType.FIXED_RATE
            freq = 1
            dcc = "30E/360"
            bdc = "ModifiedFollowing"
            cal_name = "WeekendsOnly"
            ccy = "EUR"
            mkt = "EU"
            issuer = _ISSUERS[idx % len(_ISSUERS)]
            sector = _SECTORS[idx % len(_SECTORS)]
            rating = _RATINGS_CORP[idx % len(_RATINGS_CORP)]
            rec_days = None

        # Assign coupon types: ZERO, STEP_UP, AMORTISING, FIXED
        ctype = CouponType.FIXED
        coupon_rate: float = round(float(rng.uniform(0.045, 0.105)), 4)
        coupon_steps: list[CouponStep] | None = None
        amort_steps: list[AmortisationStep] | None = None
        redemption_val: float | None = None

        if idx % 17 == 1:
            ctype = CouponType.ZERO
            inst_type = InstrumentType.ZERO_COUPON
            freq = 0
            coupon_rate = 0.0
        elif idx % 23 == 2 and years >= 3:
            ctype = CouponType.STEP_UP
            inst_type = InstrumentType.STEP_UP
            step_dt = add_months(issue, 12)
            if step_dt < mat:
                coupon_steps = [
                    CouponStep(effective_date=issue, rate=coupon_rate),
                    CouponStep(
                        effective_date=step_dt, rate=round(min(0.25, coupon_rate + 0.01), 4)
                    ),
                ]
        elif idx % 29 == 3 and years >= 4:
            ctype = CouponType.AMORTISING
            inst_type = InstrumentType.AMORTISING
            d1 = add_months(issue, (years // 2) * 12)
            if issue < d1 < mat:
                amort_steps = [
                    AmortisationStep(date=d1, principal_pct=0.5),
                    AmortisationStep(date=mat, principal_pct=0.5),
                ]
        elif idx % 31 == 4:
            redemption_val = 102.0

        # Add front or back stub on a fraction of fixed regular bonds
        if ctype == CouponType.FIXED and freq in (1, 2) and idx % 13 == 5 and years >= 4:
            step = 12 // freq
            if idx % 26 == 5:
                cand_first = add_months(issue, max(2, step - 2))
                if issue < cand_first < mat:
                    first_cpn = cand_first
            else:
                cand_pen = add_months(mat, -max(2, step - 2))
                if issue < cand_pen < mat:
                    pen_cpn = cand_pen

        bonds.append(
            TermSheet(
                bond_id=bond_id,
                isin=f"{mkt}00{idx:010d}"[:12],
                name=f"{issuer} {coupon_rate * 100:.2f}% {mat.year}",
                issuer=issuer,
                sector=sector,
                rating=rating,
                currency=ccy,
                market=mkt,
                instrument_type=inst_type,
                preset=preset,
                face_value=100.0,
                issue_date=issue,
                first_coupon_date=first_cpn,
                penultimate_coupon_date=pen_cpn,
                maturity_date=mat,
                coupon_type=ctype,
                coupon_rate=coupon_rate,
                coupon_steps=coupon_steps,
                frequency=freq,
                day_count=dcc,
                business_day_convention=bdc,
                calendar=cal_name,
                end_of_month=eom,
                settlement_days=1 if mkt in ("IN", "US") else 2,
                record_date_days=rec_days,
                redemption_value=redemption_val,
                amortisation_schedule=amort_steps,
            )
        )

    return bonds
