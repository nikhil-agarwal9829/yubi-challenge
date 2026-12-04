"""Pure value normalisers for headers, numbers, rates, dates, frequencies, and conventions."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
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
_RATE_PCT_RE = re.compile(r"^\s*([+-]?[0-9][0-9,\.\s]*)\s*%\s*$")
_RATE_BP_RE = re.compile(r"^\s*([+-]?[0-9][0-9,\.\s]*)\s*(?:bp|bps|basis\s*points?)\s*$", re.I)
_TENOR_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([DWMY])\s*$", re.I)

_DECIMAL_COMMA_RE = re.compile(r"^[+-]?\d+,\d{1,2}$")
_THOUSANDS_GROUPED_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{2,3})*,\d{3}(?:\.\d+)?$")

RATE_DECIMAL_THRESHOLD = 0.30
RATE_WEAK_EVIDENCE_FLOOR = 0.20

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


@dataclass(frozen=True)
class ColumnUnitDecision:
    """Inferred unit and decimal-comma policy for one rate, yield, or spread column."""

    unit: Literal["decimal", "percent", "bps"]
    evidence: str
    weak_evidence: bool
    allow_decimal_comma: bool
    plain_count: int
    min_plain: float | None
    max_plain: float | None
    override: bool

    def to_report_dict(self) -> dict[str, Any]:
        """Serialize decision for IngestionReport.column_units."""
        return {
            "unit": self.unit,
            "evidence": self.evidence,
            "weak_evidence": self.weak_evidence,
            "allow_decimal_comma": self.allow_decimal_comma,
            "plain_count": self.plain_count,
            "min_plain": self.min_plain,
            "max_plain": self.max_plain,
            "override": self.override,
        }


@dataclass
class ColumnScanStats:
    """Streaming O(1)-memory statistics collected across a single column."""

    field_name: str
    has_thousands: bool = False
    suffixed_count: int = 0
    plain_count: int = 0
    min_plain: float | None = None
    max_plain: float | None = None
    max_abs_plain: float = 0.0

    def observe(self, raw_val: Any) -> None:
        """Update column statistics from one raw cell without retaining rows."""
        if is_blank(raw_val):
            return
        if isinstance(raw_val, bool):
            return
        if isinstance(raw_val, (int, float)):
            num = float(raw_val)
            if not math.isfinite(num):
                return
            self._record_plain(num)
            return

        text = str(raw_val).strip()
        m_pct = _RATE_PCT_RE.match(text)
        if m_pct:
            body = _strip_currency_and_spaces(m_pct.group(1))
            if _THOUSANDS_GROUPED_RE.match(body):
                self.has_thousands = True
            self.suffixed_count += 1
            return

        m_bp = _RATE_BP_RE.match(text)
        if m_bp:
            body = _strip_currency_and_spaces(m_bp.group(1))
            if _THOUSANDS_GROUPED_RE.match(body):
                self.has_thousands = True
            self.suffixed_count += 1
            return

        body = _strip_currency_and_spaces(text)
        if _THOUSANDS_GROUPED_RE.match(body):
            self.has_thousands = True
        try:
            parsed_val, _ = parse_number_with_meta(raw_val, allow_decimal_comma=True)
        except ValueError:
            return
        if parsed_val is not None:
            self._record_plain(parsed_val)

    def _record_plain(self, num: float) -> None:
        self.plain_count += 1
        if self.min_plain is None or num < self.min_plain:
            self.min_plain = num
        if self.max_plain is None or num > self.max_plain:
            self.max_plain = num
        abs_v = abs(num)
        if abs_v > self.max_abs_plain:
            self.max_abs_plain = abs_v

    def resolve(
        self,
        *,
        rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
        is_spread: bool = False,
    ) -> ColumnUnitDecision:
        """Choose column unit once across all observed cells."""
        allow_dc = not self.has_thousands
        if rate_unit != "auto":
            return ColumnUnitDecision(
                unit=rate_unit,
                evidence=f"explicit --rate-unit={rate_unit} override",
                weak_evidence=False,
                allow_decimal_comma=allow_dc,
                plain_count=self.plain_count,
                min_plain=self.min_plain,
                max_plain=self.max_plain,
                override=True,
            )

        if self.plain_count == 0:
            default_unit: Literal["decimal", "percent", "bps"] = "bps" if is_spread else "percent"
            return ColumnUnitDecision(
                unit=default_unit,
                evidence=f"all {self.suffixed_count} non-blank cells had explicit %/bp suffixes",
                weak_evidence=False,
                allow_decimal_comma=allow_dc,
                plain_count=0,
                min_plain=None,
                max_plain=None,
                override=False,
            )

        if self.max_abs_plain <= RATE_DECIMAL_THRESHOLD:
            weak = self.max_abs_plain >= RATE_WEAK_EVIDENCE_FLOOR
            target_desc = "decimal (scaled *10000 to bps)" if is_spread else "decimal"
            return ColumnUnitDecision(
                unit="decimal",
                evidence=(
                    f"all {self.plain_count} plain numeric values <= {RATE_DECIMAL_THRESHOLD:.2f} "
                    f"(min={self.min_plain:g}, max={self.max_plain:g}) -> {target_desc}"
                ),
                weak_evidence=weak,
                allow_decimal_comma=allow_dc,
                plain_count=self.plain_count,
                min_plain=self.min_plain,
                max_plain=self.max_plain,
                override=False,
            )

        chosen_unit: Literal["decimal", "percent", "bps"] = "bps" if is_spread else "percent"
        return ColumnUnitDecision(
            unit=chosen_unit,
            evidence=(
                f"plain numeric max_abs={self.max_abs_plain:g} > {RATE_DECIMAL_THRESHOLD:.2f} "
                f"across {self.plain_count} values -> {chosen_unit}"
            ),
            weak_evidence=False,
            allow_decimal_comma=allow_dc,
            plain_count=self.plain_count,
            min_plain=self.min_plain,
            max_plain=self.max_plain,
            override=False,
        )


def is_blank(value: Any) -> bool:
    """Return True if value represents an empty/missing cell."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in ("", "na", "n/a", "null", "none", "-")
    return False


def _strip_currency_and_spaces(text: str) -> str:
    cleaned = _CURRENCY_PREFIX_RE.sub("", text).strip()
    return cleaned.replace(" ", "")


def normalise_header(raw: str) -> str:
    """Normalise a raw header string into clean snake_case without unit annotations."""
    cleaned = raw.lstrip("\ufeff").strip()
    cleaned = _PARENS_UNIT_RE.sub(" ", cleaned)
    cleaned = _CAMEL_RE_1.sub(r"\1_\2", cleaned)
    cleaned = _CAMEL_RE_2.sub(r"\1_\2", cleaned)
    cleaned = cleaned.lower()
    cleaned = _NON_ALNUM_RE.sub("_", cleaned).strip("_")
    return cleaned


def parse_decimal_with_meta(
    value: Any,
    *,
    allow_decimal_comma: bool = True,
) -> tuple[Decimal | None, bool]:
    """Parse numeric input to exact Decimal and return (decimal_value, used_decimal_comma)."""
    if is_blank(value):
        return None, False
    if isinstance(value, bool):
        raise ValueError(f"Expected number, got bool {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite numeric value: {value!r}")
        return value, False
    if isinstance(value, int):
        return Decimal(value), False
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"Non-finite numeric value: {value!r}")
        return Decimal(str(value)), False

    text = str(value).strip()
    text = _CURRENCY_PREFIX_RE.sub("", text).strip()

    mult = Decimal("1")
    m_ind = _INDIAN_SUFFIX_RE.match(text)
    if m_ind:
        text = m_ind.group(1)
        unit = m_ind.group(2).lower()
        mult = Decimal("10000000") if unit.startswith("c") else Decimal("100000")

    compact = text.replace(" ", "")
    if _DECIMAL_COMMA_RE.match(compact):
        if not allow_decimal_comma:
            raise ValueError(f"Ambiguous decimal-comma value {value!r} in thousands-grouped column")
        try:
            dec = Decimal(compact.replace(",", ".")) * mult
        except InvalidOperation as exc:
            raise ValueError(f"Invalid numeric value: {value!r}") from exc
        if not dec.is_finite():
            raise ValueError(f"Non-finite numeric value: {value!r}")
        return dec, True

    compact_no_commas = compact.replace(",", "")
    try:
        dec = Decimal(compact_no_commas) * mult
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Non-finite numeric value: {value!r}")
    return dec, False


def parse_number_with_meta(
    value: Any,
    *,
    allow_decimal_comma: bool = True,
) -> tuple[float | None, bool]:
    """Parse number and return (float_value, used_decimal_comma)."""
    dec, used_dc = parse_decimal_with_meta(value, allow_decimal_comma=allow_decimal_comma)
    if dec is None:
        return None, False
    num = float(dec)
    if not math.isfinite(num):
        raise ValueError(f"Non-finite numeric value: {value!r}")
    return num, used_dc


def normalise_number(value: Any, *, allow_decimal_comma: bool = True) -> float | None:
    """Parse numeric values, stripping currency symbols, commas, Indian grouping, and lakh/crore."""
    num, _ = parse_number_with_meta(value, allow_decimal_comma=allow_decimal_comma)
    return num


def normalise_rate(
    value: Any,
    *,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    column_unit: Literal["decimal", "percent", "bps"] | None = None,
    allow_decimal_comma: bool = True,
) -> tuple[float | None, str | None, bool]:
    """Normalise rate strings ('8.25%', '825bp') and numbers in Decimal before float conversion.

    Returns (stored_decimal_value, conversion_log_from_stored_value, used_decimal_comma).
    """
    if is_blank(value):
        return None, None, False

    if isinstance(value, str):
        text = value.strip()
        m_pct = _RATE_PCT_RE.match(text)
        if m_pct:
            raw_dec, used_dc = parse_decimal_with_meta(
                m_pct.group(1), allow_decimal_comma=allow_decimal_comma
            )
            assert raw_dec is not None
            stored = float(raw_dec / Decimal("100"))
            dc_note = "; decimal-comma" if used_dc else ""
            return stored, f"{value!r} -> {stored:.10g} (% to decimal{dc_note})", used_dc
        m_bp = _RATE_BP_RE.match(text)
        if m_bp:
            raw_dec, used_dc = parse_decimal_with_meta(
                m_bp.group(1), allow_decimal_comma=allow_decimal_comma
            )
            assert raw_dec is not None
            stored = float(raw_dec / Decimal("10000"))
            dc_note = "; decimal-comma" if used_dc else ""
            return stored, f"{value!r} -> {stored:.10g} (bp to decimal{dc_note})", used_dc

    dec, used_dc = parse_decimal_with_meta(value, allow_decimal_comma=allow_decimal_comma)
    if dec is None:
        return None, None, False

    effective_unit: Literal["decimal", "percent", "bps"]
    if rate_unit != "auto":
        effective_unit = rate_unit
    elif column_unit is not None:
        effective_unit = column_unit
    else:
        effective_unit = "decimal" if abs(dec) <= Decimal("0.30") else "percent"

    if effective_unit == "percent":
        stored = float(dec / Decimal("100"))
        dc_note = "; decimal-comma" if used_dc else ""
        return stored, f"{value!r} -> {stored:.10g} (percent to decimal{dc_note})", used_dc
    if effective_unit == "bps":
        stored = float(dec / Decimal("10000"))
        dc_note = "; decimal-comma" if used_dc else ""
        return stored, f"{value!r} -> {stored:.10g} (bps to decimal{dc_note})", used_dc

    stored = float(dec)
    if used_dc:
        return stored, f"{value!r} -> {stored:.10g} (decimal-comma as decimal)", True
    return stored, None, False


def normalise_spread_bps(
    value: Any,
    *,
    rate_unit: Literal["auto", "percent", "decimal", "bps"] = "auto",
    column_unit: Literal["decimal", "percent", "bps"] | None = None,
    allow_decimal_comma: bool = True,
) -> tuple[float | None, str | None, bool]:
    """Normalise spread strings/numbers in Decimal into canonical basis points (bps).

    Returns (stored_bps_value, conversion_log_from_stored_value, used_decimal_comma).
    """
    if is_blank(value):
        return None, None, False

    if isinstance(value, str):
        text = value.strip()
        m_pct = _RATE_PCT_RE.match(text)
        if m_pct:
            raw_dec, used_dc = parse_decimal_with_meta(
                m_pct.group(1), allow_decimal_comma=allow_decimal_comma
            )
            assert raw_dec is not None
            stored = float(raw_dec * Decimal("100"))
            dc_note = "; decimal-comma" if used_dc else ""
            return stored, f"{value!r} -> {stored:.10g} (% to bps{dc_note})", used_dc
        m_bp = _RATE_BP_RE.match(text)
        if m_bp:
            raw_dec, used_dc = parse_decimal_with_meta(
                m_bp.group(1), allow_decimal_comma=allow_decimal_comma
            )
            assert raw_dec is not None
            stored = float(raw_dec)
            dc_note = "; decimal-comma" if used_dc else ""
            return stored, f"{value!r} -> {stored:.10g} (explicit bps{dc_note})", used_dc

    dec, used_dc = parse_decimal_with_meta(value, allow_decimal_comma=allow_decimal_comma)
    if dec is None:
        return None, None, False

    effective_unit: Literal["decimal", "percent", "bps"]
    if rate_unit != "auto":
        effective_unit = rate_unit
    elif column_unit is not None:
        effective_unit = column_unit
    else:
        effective_unit = "decimal" if abs(dec) <= Decimal("0.30") else "bps"

    if effective_unit == "decimal":
        stored = float(dec * Decimal("10000"))
        dc_note = "; decimal-comma" if used_dc else ""
        return stored, f"{value!r} -> {stored:.10g} (decimal to bps{dc_note})", used_dc
    if effective_unit == "percent":
        stored = float(dec * Decimal("100"))
        dc_note = "; decimal-comma" if used_dc else ""
        return stored, f"{value!r} -> {stored:.10g} (percent to bps{dc_note})", used_dc

    stored = float(dec)
    if used_dc:
        return stored, f"{value!r} -> {stored:.10g} (decimal-comma as bps)", True
    return stored, None, False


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
