"""Pure value normalisers for headers, numbers, rates, dates, frequencies, and conventions."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Literal

_EXCEL_EPOCH = date(1899, 12, 30)

_CAMEL_RE_1 = re.compile(r"(.)([A-Z][a-z]+)")
_CAMEL_RE_2 = re.compile(r"([a-z0-9])([A-Z])")
_PARENS_UNIT_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]\s*")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_CURRENCY_PREFIX_RE = re.compile(r"^\s*(?:INR|USD|EUR|GBP|JPY|RS\.?|₹|\$|€|£)\s*", re.I)
_INDIAN_SUFFIX_RE = re.compile(
    r"^\s*([+-]?[0-9][0-9,\.]*)\s*(crore|crores|cr|lakh|lakhs|lac|lacs)\s*$", re.I
)
_RATE_PCT_RE = re.compile(r"^\s*([+-]?[0-9][0-9,\.]*)\s*%\s*$")
_RATE_BP_RE = re.compile(r"^\s*([+-]?[0-9][0-9,\.]*)\s*(?:bp|bps|basis\s*points?)\s*$", re.I)
_TENOR_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([DWMY])\s*$", re.I)

_FREQ_MAP: dict[str, int] = {
    "1": 1,
    "1.0": 1,
    "a": 1,
    "ann": 1,
    "annual": 1,
    "annually": 1,
    "yearly": 1,
    "1y": 1,
    "2": 2,
    "2.0": 2,
    "s": 2,
    "sa": 2,
    "s/a": 2,
    "semi": 2,
    "semi-annual": 2,
    "semiannual": 2,
    "semi_annual": 2,
    "half-yearly": 2,
    "half_yearly": 2,
    "halfyearly": 2,
    "h": 2,
    "4": 4,
    "4.0": 4,
    "q": 4,
    "qtr": 4,
    "quarterly": 4,
    "12": 12,
    "12.0": 12,
    "m": 12,
    "mon": 12,
    "monthly": 12,
    "0": 0,
    "0.0": 0,
    "z": 0,
    "zero": 0,
    "none": 0,
    "bullet": 0,
    "at_maturity": 0,
    "at maturity": 0,
}

_DAY_COUNT_MAP: dict[str, str] = {
    "act/365f": "ACT/365F",
    "act/365 fixed": "ACT/365F",
    "act/365fixed": "ACT/365F",
    "actual/365 fixed": "ACT/365F",
    "actual/365 (fixed)": "ACT/365F",
    "actual/365f": "ACT/365F",
    "a/365f": "ACT/365F",
    "a/365": "ACT/365F",
    "act/365": "ACT/365F",
    "actual/365": "ACT/365F",
    "act/360": "ACT/360",
    "actual/360": "ACT/360",
    "a/360": "ACT/360",
    "30/360": "30/360_US",
    "30/360 us": "30/360_US",
    "30/360_us": "30/360_US",
    "30u/360": "30/360_US",
    "bond basis": "30/360_US",
    "30/360 bond basis": "30/360_US",
    "30/360 usa": "30/360_US",
    "30/360 us sia": "30/360_US_SIA",
    "30/360_us_sia": "30/360_US_SIA",
    "30/360 sia": "30/360_US_SIA",
    "30e/360": "30E/360",
    "30/360e": "30E/360",
    "30e/360 eurobond": "30E/360",
    "eurobond": "30E/360",
    "eurobond basis": "30E/360",
    "act/act icma": "ACT/ACT_ICMA",
    "act/act_icma": "ACT/ACT_ICMA",
    "actual/actual (icma)": "ACT/ACT_ICMA",
    "actual/actual icma": "ACT/ACT_ICMA",
    "act/act isma": "ACT/ACT_ICMA",
    "actual/actual (isma)": "ACT/ACT_ICMA",
    "actual/actual bond": "ACT/ACT_ICMA",
    "act/act": "ACT/ACT_ICMA",
    "a/a": "ACT/ACT_ICMA",
    "act/act isda": "ACT/ACT_ISDA",
    "act/act_isda": "ACT/ACT_ISDA",
    "actual/actual (isda)": "ACT/ACT_ISDA",
    "actual/actual isda": "ACT/ACT_ISDA",
    "actual/actual": "ACT/ACT_ISDA",
    "act/365l": "ACT/365L",
    "actual/365l": "ACT/365L",
    "act/365 leap": "ACT/365L",
}

_BDC_MAP: dict[str, str] = {
    "unadjusted": "Unadjusted",
    "u": "Unadjusted",
    "none": "Unadjusted",
    "no_adj": "Unadjusted",
    "following": "Following",
    "f": "Following",
    "follow": "Following",
    "modifiedfollowing": "ModifiedFollowing",
    "modified_following": "ModifiedFollowing",
    "modified following": "ModifiedFollowing",
    "mod_following": "ModifiedFollowing",
    "mod following": "ModifiedFollowing",
    "mf": "ModifiedFollowing",
    "modfoll": "ModifiedFollowing",
    "preceding": "Preceding",
    "p": "Preceding",
    "prev": "Preceding",
}

_COUPON_TYPE_MAP: dict[str, str] = {
    "fixed": "fixed",
    "fixed_rate": "fixed",
    "fixed rate": "fixed",
    "bullet": "fixed",
    "zero": "zero",
    "zero_coupon": "zero",
    "zero coupon": "zero",
    "zcb": "zero",
    "step_up": "step_up",
    "step-up": "step_up",
    "stepup": "step_up",
    "step up": "step_up",
    "amortising": "amortising",
    "amortizing": "amortising",
    "amort": "amortising",
    "tbill_discount": "tbill_discount",
    "tbill": "tbill_discount",
    "t-bill": "tbill_discount",
    "discount": "tbill_discount",
}


def is_blank(value: Any) -> bool:
    """Return True if value represents an empty/missing cell."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("", "na", "n/a", "null", "none", "-")
    return False


def normalise_header(raw: str) -> str:
    """Normalise a raw header string into clean snake_case without unit annotations."""
    cleaned = raw.lstrip("\ufeff").strip()
    cleaned = _PARENS_UNIT_RE.sub(" ", cleaned)
    cleaned = _CAMEL_RE_1.sub(r"\1_\2", cleaned)
    cleaned = _CAMEL_RE_2.sub(r"\1_\2", cleaned)
    cleaned = cleaned.lower()
    cleaned = _NON_ALNUM_RE.sub("_", cleaned).strip("_")
    return cleaned


def normalise_number(value: Any) -> float | None:
    """Parse numeric values, stripping currency symbols, commas, Indian grouping, and lakh/crore."""
    if is_blank(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"Expected number, got bool {value!r}")
    if isinstance(value, (int, float)):
        num = float(value)
        if not math.isfinite(num):
            raise ValueError(f"Non-finite numeric value: {value!r}")
        return num

    text = str(value).strip()
    text = _CURRENCY_PREFIX_RE.sub("", text).strip()

    mult = 1.0
    m_ind = _INDIAN_SUFFIX_RE.match(text)
    if m_ind:
        text = m_ind.group(1)
        unit = m_ind.group(2).lower()
        mult = 1e7 if unit.startswith("c") else 1e5

    # Strip spaces and commas (handles both Western 1,000,000 and Indian 1,00,000)
    compact = text.replace(",", "").replace(" ", "")
    try:
        num = float(compact) * mult
    except ValueError as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc
    if not math.isfinite(num):
        raise ValueError(f"Non-finite numeric value: {value!r}")
    return num


def normalise_rate(
    value: Any,
    *,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
) -> tuple[float | None, str | None]:
    """Normalise rate strings ('8.25%', '825bp') and numbers into decimal rates."""
    if is_blank(value):
        return None, None

    if isinstance(value, str):
        text = value.strip()
        m_pct = _RATE_PCT_RE.match(text)
        if m_pct:
            raw_num = normalise_number(m_pct.group(1))
            assert raw_num is not None
            return raw_num / 100.0, f"{value!r} -> {raw_num / 100.0:.8g} (% to decimal)"
        m_bp = _RATE_BP_RE.match(text)
        if m_bp:
            raw_num = normalise_number(m_bp.group(1))
            assert raw_num is not None
            return raw_num / 10_000.0, f"{value!r} -> {raw_num / 10_000.0:.8g} (bp to decimal)"

    num = normalise_number(value)
    if num is None:
        return None, None

    if rate_unit == "percent":
        return num / 100.0, f"{value!r} -> {num / 100.0:.8g} (percent override)"
    if rate_unit == "bps":
        return num / 10_000.0, f"{value!r} -> {num / 10_000.0:.8g} (bps override)"
    if rate_unit == "decimal":
        return num, None

    # auto mode: > 1 treated as percentage points, <= 1 treated as decimal
    if abs(num) > 1.0:
        dec = num / 100.0
        return dec, f"{value!r} -> {dec:.8g} (auto >1% to decimal)"
    return num, None


def normalise_date(
    value: Any,
    *,
    dayfirst: bool = True,
) -> tuple[date | None, str | None, bool]:
    """Parse ISO, DMY/MDY, Mon-YYYY, YYYYMMDD, and Excel serial dates.

    Returns (parsed_date, conversion_note, is_ambiguous).
    """
    if is_blank(value):
        return None, None, False

    if isinstance(value, datetime):
        return value.date(), None, False
    if isinstance(value, date):
        return value, None, False

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise ValueError(f"Non-finite date serial: {value!r}")
        serial_int = round(float(value))
        # Distinguish YYYYMMDD integer (e.g. 20261204) vs Excel serial (~1..100000)
        if 19000101 <= serial_int <= 22001231:
            parsed = datetime.strptime(str(serial_int), "%Y%m%d").date()
            return parsed, f"{value!r} -> {parsed.isoformat()} (YYYYMMDD int)", False
        if 1 <= serial_int <= 2958465:
            parsed = _EXCEL_EPOCH + timedelta(days=serial_int)
            return parsed, f"{value!r} -> {parsed.isoformat()} (Excel serial)", False
        raise ValueError(f"Date number out of range: {value!r}")

    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        parsed = datetime.strptime(text, "%Y%m%d").date()
        return parsed, f"{value!r} -> {parsed.isoformat()} (YYYYMMDD)", False

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return date.fromisoformat(text), None, False

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}.*", text):
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        return parsed, f"{value!r} -> {parsed.isoformat()} (ISO datetime)", False

    # Pure numeric string could be Excel serial
    if re.fullmatch(r"\d{4,6}(?:\.\d+)?", text):
        serial_num = round(float(text))
        if 1 <= serial_num <= 2958465:
            parsed = _EXCEL_EPOCH + timedelta(days=serial_num)
            return parsed, f"{value!r} -> {parsed.isoformat()} (Excel serial)", False

    # Slash or dash numeric formats
    m_num = re.fullmatch(r"(\d{1,2})([/-])(\d{1,2})\2(\d{2,4})", text)
    if m_num:
        p1, _, p2, yr_s = m_num.groups()
        a, b = int(p1), int(p2)
        yr = int(yr_s)
        if len(yr_s) == 2:
            yr += 2000 if yr < 70 else 1900
        ambiguous = a <= 12 and b <= 12 and a != b
        day, month = (a, b) if dayfirst else (b, a)
        # Fallback if strictly > 12 in month slot
        if month > 12 and day <= 12:
            day, month = month, day
            ambiguous = False
        parsed = date(yr, month, day)
        note = f"{value!r} -> {parsed.isoformat()} ({'DMY' if dayfirst else 'MDY'})"
        return parsed, note, ambiguous

    # Year-first slash: YYYY/MM/DD
    m_ymd = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if m_ymd:
        parsed = date(int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3)))
        return parsed, f"{value!r} -> {parsed.isoformat()} (YYYY/MM/DD)", False

    # Text month formats (DD-Mon-YYYY, DD Mon YYYY, DD-Month-YYYY)
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%d-%B-%Y", "%d %B %Y", "%d-%b-%y", "%b %d, %Y"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            return parsed, f"{value!r} -> {parsed.isoformat()} ({fmt})", False
        except ValueError:
            continue

    raise ValueError(f"Unrecognised date format: {value!r}")


def normalise_frequency(value: Any) -> int | None:
    """Normalise frequency labels/numbers into canonical integer {0, 1, 2, 4, 12}."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Invalid frequency boolean: {value!r}")
    key = str(value).strip().lower()
    if key in _FREQ_MAP:
        return _FREQ_MAP[key]
    if is_blank(value):
        return None
    raise ValueError(f"Unrecognised frequency: {value!r}")


def normalise_day_count(value: Any) -> str | None:
    """Normalise day-count spellings to canonical registry keys."""
    if is_blank(value):
        return None
    key = " ".join(str(value).strip().lower().split())
    if key in _DAY_COUNT_MAP:
        return _DAY_COUNT_MAP[key]
    raise ValueError(f"Unrecognised day_count convention: {value!r}")


def normalise_bdc(value: Any) -> str | None:
    """Normalise business-day convention spellings to canonical registry keys."""
    if value is None:
        return None
    key = " ".join(str(value).strip().lower().split())
    if key in _BDC_MAP:
        return _BDC_MAP[key]
    if is_blank(value):
        return None
    raise ValueError(f"Unrecognised business_day_convention: {value!r}")


def normalise_coupon_type(value: Any) -> str | None:
    """Normalise coupon_type labels."""
    if is_blank(value):
        return None
    key = " ".join(str(value).strip().lower().split())
    if key in _COUPON_TYPE_MAP:
        return _COUPON_TYPE_MAP[key]
    raise ValueError(f"Unrecognised coupon_type: {value!r}")


def normalise_boolean(value: Any) -> bool | None:
    """Normalise boolean flags."""
    if is_blank(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value in (0, 1):
            return bool(value)
        raise ValueError(f"Invalid boolean number: {value!r}")
    key = str(value).strip().lower()
    if key in ("true", "t", "yes", "y", "1"):
        return True
    if key in ("false", "f", "no", "n", "0"):
        return False
    raise ValueError(f"Invalid boolean value: {value!r}")


def normalise_tenor(value: Any) -> float | None:
    """Normalise curve tenor ('3M', '6M', '1Y', '91D', or float years) to years."""
    if is_blank(value):
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        num = float(value)
        if not math.isfinite(num) or num <= 0.0:
            raise ValueError(f"Tenor years must be finite and > 0: {value!r}")
        return num
    text = str(value).strip()
    m = _TENOR_RE.match(text)
    if m:
        amt = float(m.group(1))
        unit = m.group(2).upper()
        factor = {"D": 1.0 / 365.0, "W": 7.0 / 365.0, "M": 1.0 / 12.0, "Y": 1.0}[unit]
        res = amt * factor
        if res <= 0.0:
            raise ValueError(f"Tenor must be > 0: {value!r}")
        return res
    parsed_num = normalise_number(text)
    if parsed_num is None or parsed_num <= 0.0:
        raise ValueError(f"Invalid tenor: {value!r}")
    return parsed_num
