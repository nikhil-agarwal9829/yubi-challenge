"""Named market convention presets (Indian RBI/SEBI/FIMMDA + international benchmarks)."""

from __future__ import annotations

from dataclasses import dataclass

from bondsmith.conventions.registry import Registry
from bondsmith.domain.enums import CouponType, InstrumentType


@dataclass(frozen=True)
class MarketPreset:
    """Bundled fixed-income conventions for a market segment."""

    name: str
    currency: str
    market: str
    instrument_type: InstrumentType
    coupon_type: CouponType
    frequency: int
    day_count: str
    business_day_convention: str
    maturity_bdc: str
    calendar: str
    settlement_days: int
    record_date_days: int
    citation: str


PRESET_REGISTRY: Registry[MarketPreset] = Registry("preset")

# Indian Government Securities (RBI & FIMMDA Handbook; see data/reference/SOURCES.md)
PRESET_REGISTRY.register(
    "IN_GSEC",
    MarketPreset(
        name="IN_GSEC",
        currency="INR",
        market="IN",
        instrument_type=InstrumentType.GSEC,
        coupon_type=CouponType.FIXED,
        frequency=2,
        day_count="30/360_US",
        business_day_convention="Following",
        maturity_bdc="Preceding",
        calendar="IN_NSE",
        settlement_days=1,
        record_date_days=1,
        citation=(
            "RBI G-Sec conventions & FIMMDA Handbook of Market Practices "
            "(data/reference/SOURCES.md)"
        ),
    ),
)

# Indian Treasury Bills 91D/182D/364D (RBI, FIMMDA, CCIL; see data/reference/SOURCES.md)
PRESET_REGISTRY.register(
    "IN_TBILL",
    MarketPreset(
        name="IN_TBILL",
        currency="INR",
        market="IN",
        instrument_type=InstrumentType.TBILL,
        coupon_type=CouponType.TBILL_DISCOUNT,
        frequency=0,
        day_count="ACT/365F",
        business_day_convention="Following",
        maturity_bdc="Preceding",
        calendar="IN_NSE",
        settlement_days=1,
        record_date_days=0,
        citation=(
            "RBI / FIMMDA / CCIL T-Bill ACT/365F money-market convention "
            "(data/reference/SOURCES.md)"
        ),
    ),
)

# Indian Corporate Bonds (SEBI Circular CIR/IMD/DF-1/122/2016; see data/reference/SOURCES.md)
PRESET_REGISTRY.register(
    "IN_CORP_SEBI",
    MarketPreset(
        name="IN_CORP_SEBI",
        currency="INR",
        market="IN",
        instrument_type=InstrumentType.CORP_BOND,
        coupon_type=CouponType.FIXED,
        frequency=1,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Following",
        maturity_bdc="Preceding",
        calendar="IN_NSE",
        settlement_days=1,
        record_date_days=15,
        citation="SEBI Circular CIR/IMD/DF-1/122/2016 (data/reference/SOURCES.md)",
    ),
)

PRESET_REGISTRY.register(
    "US_TSY",
    MarketPreset(
        name="US_TSY",
        currency="USD",
        market="US",
        instrument_type=InstrumentType.GSEC,
        coupon_type=CouponType.FIXED,
        frequency=2,
        day_count="ACT/ACT_ICMA",
        business_day_convention="Following",
        maturity_bdc="Following",
        calendar="US_SIFMA",
        settlement_days=1,
        record_date_days=0,
        citation="US Treasury / SIFMA standard conventions (data/reference/SOURCES.md)",
    ),
)

PRESET_REGISTRY.register(
    "EUROBOND",
    MarketPreset(
        name="EUROBOND",
        currency="EUR",
        market="EU",
        instrument_type=InstrumentType.CORP_BOND,
        coupon_type=CouponType.FIXED,
        frequency=1,
        day_count="30E/360",
        business_day_convention="ModifiedFollowing",
        maturity_bdc="ModifiedFollowing",
        calendar="WeekendsOnly",
        settlement_days=2,
        record_date_days=0,
        citation="ICMA Rule 251 / Eurobond 30E/360 market convention (data/reference/SOURCES.md)",
    ),
)
