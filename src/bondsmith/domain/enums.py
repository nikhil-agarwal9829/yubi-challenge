"""Canonical enumerations for fixed-income instruments, quotes, and records."""

from __future__ import annotations

from enum import StrEnum


class InstrumentType(StrEnum):
    """Supported bond instrument classifications."""

    FIXED_RATE = "fixed_rate"
    GSEC = "gsec"
    TBILL = "tbill"
    CORP_BOND = "corp_bond"
    ZERO_COUPON = "zero_coupon"
    STEP_UP = "step_up"
    AMORTISING = "amortising"


class CouponType(StrEnum):
    """Coupon structure variants."""

    FIXED = "fixed"
    ZERO = "zero"
    STEP_UP = "step_up"
    AMORTISING = "amortising"
    TBILL_DISCOUNT = "tbill_discount"


class QuoteType(StrEnum):
    """Market quote conventions."""

    CLEAN_PRICE = "clean_price"
    DIRTY_PRICE = "dirty_price"
    YIELD = "yield"
    SPREAD = "spread"


class AuctionMode(StrEnum):
    """Primary issuance auction clearing modes."""

    UNIFORM = "uniform"
    DISCRIMINATORY = "discriminatory"


class RecordKind(StrEnum):
    """Detected tabular/structured input record kinds."""

    TERM_SHEET = "term_sheet"
    QUOTE = "quote"
    CURVE_POINT = "curve_point"
    BID = "bid"
    TERM_SHEET_AND_QUOTE = "term_sheet+quote"
