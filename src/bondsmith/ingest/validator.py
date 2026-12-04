"""Preset resolution, value normalisation per row, validation, and quarantine."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import ValidationError as PydanticValidationError

from bondsmith.domain.enums import CouponType, InstrumentType, RecordKind
from bondsmith.domain.models import Bid, CurvePoint, QuarantinedRow, Quote, TermSheet
from bondsmith.ingest.normalise import (
    ColumnUnitDecision,
    is_blank,
    normalise_bdc,
    normalise_boolean,
    normalise_coupon_type,
    normalise_date,
    normalise_day_count,
    normalise_frequency,
    normalise_number,
    normalise_rate,
    normalise_spread_bps,
    normalise_tenor,
)

RATE_FIELDS = frozenset({"coupon_rate", "par_yield", "zero_rate", "yield_rate", "bid_yield"})
SPREAD_FIELDS = frozenset({"spread_bps"})
UNIT_MANAGED_FIELDS = RATE_FIELDS | SPREAD_FIELDS

# Preset defaults (aligned with Phase 3 conventions registry)
PRESET_DEFAULTS: dict[str, dict[str, Any]] = {
    "IN_GSEC": {
        "currency": "INR",
        "market": "IN",
        "instrument_type": InstrumentType.GSEC.value,
        "coupon_type": CouponType.FIXED.value,
        "frequency": 2,
        "day_count": "30/360_US",
        "business_day_convention": "Following",
        "calendar": "IN_NSE",
        "settlement_days": 1,
    },
    "IN_TBILL": {
        "currency": "INR",
        "market": "IN",
        "instrument_type": InstrumentType.TBILL.value,
        "coupon_type": CouponType.TBILL_DISCOUNT.value,
        "frequency": 0,
        "coupon_rate": 0.0,
        "day_count": "ACT/365F",
        "business_day_convention": "Following",
        "calendar": "IN_NSE",
        "settlement_days": 1,
    },
    "IN_CORP_SEBI": {
        "currency": "INR",
        "market": "IN",
        "instrument_type": InstrumentType.CORP_BOND.value,
        "coupon_type": CouponType.FIXED.value,
        "frequency": 1,
        "day_count": "ACT/ACT_ICMA",
        "business_day_convention": "Following",
        "calendar": "IN_NSE",
        "settlement_days": 1,
    },
    "US_TSY": {
        "currency": "USD",
        "market": "US",
        "instrument_type": InstrumentType.GSEC.value,
        "coupon_type": CouponType.FIXED.value,
        "frequency": 2,
        "day_count": "ACT/ACT_ICMA",
        "business_day_convention": "Following",
        "calendar": "US_SIFMA",
        "settlement_days": 1,
    },
    "EUROBOND": {
        "currency": "EUR",
        "market": "EU",
        "instrument_type": InstrumentType.CORP_BOND.value,
        "coupon_type": CouponType.FIXED.value,
        "frequency": 1,
        "day_count": "30E/360",
        "business_day_convention": "ModifiedFollowing",
        "calendar": "WeekendsOnly",
        "settlement_days": 2,
    },
}

# Global defaults for optional TermSheet fields
# (coupon_rate, issue_date, maturity_date are NEVER defaulted)
GLOBAL_TERMSHEET_DEFAULTS: dict[str, Any] = {
    "currency": "INR",
    "instrument_type": InstrumentType.FIXED_RATE.value,
    "face_value": 100.0,
    "coupon_type": CouponType.FIXED.value,
    "day_count": "ACT/365F",
    "business_day_convention": "ModifiedFollowing",
    "calendar": "WeekendsOnly",
    "end_of_month": False,
    "settlement_days": 1,
    "ex_coupon_days": 0,
}

_TERMSHEET_FIELDS = frozenset(TermSheet.model_fields.keys()) - {"passthrough"}
_QUOTE_FIELDS = frozenset(Quote.model_fields.keys()) - {"passthrough"}
_CURVE_FIELDS = frozenset(CurvePoint.model_fields.keys()) - {"passthrough"}
_BID_FIELDS = frozenset(Bid.model_fields.keys()) - {"passthrough"}


@dataclass
class ValidationAccumulator:
    """Mutable per-stream report accumulator for ingestion chunks."""

    rows_read: int = 0
    rows_accepted: int = 0
    rows_quarantined: int = 0
    conversions: list[dict[str, Any]] = field(default_factory=list)
    defaults_applied: dict[str, int] = field(default_factory=dict)
    row_defaults: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    quarantined_rows: list[QuarantinedRow] = field(default_factory=list)
    seen_bond_ids: set[str] = field(default_factory=set)
    duplicate_bond_ids: list[str] = field(default_factory=list)
    _seen_dup_ids: set[str] = field(default_factory=set)

    def record_default(
        self,
        *,
        row_number: int,
        bond_id: str | None,
        field_name: str,
        value: Any,
        source: str,
    ) -> None:
        self.defaults_applied[field_name] = self.defaults_applied.get(field_name, 0) + 1
        entry = {
            "row_number": row_number,
            "bond_id": bond_id,
            "field": field_name,
            "value": value,
            "source": source,
        }
        self.row_defaults.append(entry)
        id_label = bond_id if bond_id else f"row#{row_number}"
        self.warnings.append(
            f"Row {row_number} ({id_label}): applied default {field_name}={value!r} ({source})"
        )


def _infer_preset(canonical: dict[str, Any], explicit_preset: str | None) -> str | None:
    raw_preset = explicit_preset or canonical.get("preset")
    if isinstance(raw_preset, str) and raw_preset.strip():
        key = raw_preset.strip().upper()
        if key in PRESET_DEFAULTS:
            return key
    market = str(canonical.get("market") or "").strip().upper()
    inst = str(canonical.get("instrument_type") or "").strip().lower()
    if market == "IN":
        if inst in ("tbill", "t-bill", "treasury_bill"):
            return "IN_TBILL"
        if inst in ("gsec", "g-sec", "gov", "sovereign"):
            return "IN_GSEC"
        if inst in ("corp", "corp_bond", "corporate"):
            return "IN_CORP_SEBI"
    if market == "US" and inst in ("gsec", "tsy", "treasury"):
        return "US_TSY"
    return None


def _parse_json_list(val: Any) -> Any:
    if is_blank(val):
        return None
    if isinstance(val, list):
        return val
    if isinstance(val, str):
        return json.loads(val)
    raise ValueError(f"Expected list or JSON array string, got {type(val).__name__}")


def _normalise_canonical_fields(
    raw_canonical: dict[str, Any],
    *,
    row_number: int,
    rate_unit: Literal["auto", "percent", "decimal", "bps"],
    dayfirst: bool,
    column_decisions: dict[str, ColumnUnitDecision],
    acc: ValidationAccumulator,
    errors: list[str],
) -> dict[str, Any]:
    out: dict[str, Any] = {}

    for key, raw_val in raw_canonical.items():
        if key not in ("business_day_convention", "frequency") and is_blank(raw_val):
            continue
        if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
            continue
        try:
            if key in (
                "bond_id",
                "isin",
                "name",
                "issuer",
                "sector",
                "rating",
                "currency",
                "market",
                "preset",
                "calendar",
                "curve_id",
                "issue_id",
                "investor_id",
            ):
                s = str(raw_val).strip()
                out[key] = s.upper() if key in ("isin", "currency", "preset") else s
            elif key == "instrument_type":
                out[key] = str(raw_val).strip().lower()
            elif key == "coupon_type":
                out[key] = normalise_coupon_type(raw_val)
            elif key in RATE_FIELDS:
                decision = column_decisions.get(key)
                dec, note, used_dc = normalise_rate(
                    raw_val,
                    rate_unit=rate_unit,
                    column_unit=decision.unit if decision is not None else None,
                    allow_decimal_comma=decision.allow_decimal_comma if decision else True,
                )
                if dec is not None:
                    if key == "coupon_rate" and (dec < 0.0 or dec > 0.5):
                        errors.append("coupon_rate out of bounds")
                        continue
                    out[key] = dec
                    if used_dc:
                        acc.warnings.append(
                            f"Row {row_number}: parsed ambiguous decimal-comma {raw_val!r} "
                            f"for {key} as stored value {dec:.10g}"
                        )
                    if note and len(acc.conversions) < 500:
                        acc.conversions.append(
                            {"row_number": row_number, "field": key, "detail": note}
                        )
            elif key in SPREAD_FIELDS:
                decision = column_decisions.get(key)
                bps_val, note, used_dc = normalise_spread_bps(
                    raw_val,
                    rate_unit=rate_unit,
                    column_unit=decision.unit if decision is not None else None,
                    allow_decimal_comma=decision.allow_decimal_comma if decision else True,
                )
                if bps_val is not None:
                    out[key] = bps_val
                    if used_dc:
                        acc.warnings.append(
                            f"Row {row_number}: parsed ambiguous decimal-comma {raw_val!r} "
                            f"for {key} as stored value {bps_val:.10g} bps"
                        )
                    if note and len(acc.conversions) < 500:
                        acc.conversions.append(
                            {"row_number": row_number, "field": key, "detail": note}
                        )
            elif key in (
                "face_value",
                "issue_price",
                "redemption_value",
                "clean_price",
                "dirty_price",
                "bid",
                "ask",
                "discount_factor",
                "bid_price",
                "quantity",
            ):
                num = normalise_number(raw_val)
                if num is not None:
                    out[key] = num
            elif key in (
                "issue_date",
                "dated_date",
                "first_coupon_date",
                "penultimate_coupon_date",
                "maturity_date",
                "trade_date",
                "settlement_date",
                "as_of_date",
            ):
                dt, note, ambiguous = normalise_date(raw_val, dayfirst=dayfirst)
                if dt is not None:
                    out[key] = dt
                    if note and len(acc.conversions) < 500:
                        acc.conversions.append(
                            {"row_number": row_number, "field": key, "detail": note}
                        )
                    if ambiguous:
                        acc.warnings.append(
                            f"Row {row_number}: ambiguous date {raw_val!r} for {key} "
                            f"parsed with dayfirst={dayfirst} as {dt.isoformat()}"
                        )
            elif key == "frequency":
                out[key] = normalise_frequency(raw_val)
            elif key == "day_count":
                out[key] = normalise_day_count(raw_val)
            elif key == "business_day_convention":
                out[key] = normalise_bdc(raw_val)
            elif key in ("end_of_month", "is_stale"):
                out[key] = normalise_boolean(raw_val)
            elif key in ("settlement_days", "ex_coupon_days", "record_date_days"):
                num = normalise_number(raw_val)
                if num is not None:
                    if abs(num - round(num)) > 1e-9:
                        raise ValueError(f"{key} must be an integer, got {raw_val!r}")
                    out[key] = round(num)
            elif key == "tenor":
                out["tenor"] = str(raw_val).strip().upper()
                if "tenor_years" not in out and is_blank(raw_canonical.get("tenor_years")):
                    out["tenor_years"] = normalise_tenor(raw_val)
            elif key == "tenor_years":
                out["tenor_years"] = normalise_tenor(raw_val)
            elif key == "quote_type":
                out[key] = str(raw_val).strip().lower()
            elif key in ("coupon_steps", "amortisation_schedule", "call_schedule", "put_schedule"):
                out[key] = _parse_json_list(raw_val)
            else:
                out[key] = raw_val
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            errors.append(f"{key}: {exc}")

    return out


def _apply_termsheet_defaults(
    data: dict[str, Any],
    *,
    row_number: int,
    explicit_preset: str | None,
    acc: ValidationAccumulator,
) -> dict[str, Any]:
    out = dict(data)
    if not out.get("bond_id") and out.get("isin"):
        out["bond_id"] = out["isin"]
        acc.record_default(
            row_number=row_number,
            bond_id=str(out["bond_id"]),
            field_name="bond_id",
            value=out["bond_id"],
            source="derived from isin",
        )

    bond_label = str(out.get("bond_id")) if out.get("bond_id") else None
    preset_name = _infer_preset(out, explicit_preset)
    if preset_name is not None:
        if not out.get("preset"):
            out["preset"] = preset_name
        for field_name, default_val in PRESET_DEFAULTS[preset_name].items():
            if field_name not in out or out[field_name] is None:
                out[field_name] = default_val
                acc.record_default(
                    row_number=row_number,
                    bond_id=bond_label,
                    field_name=field_name,
                    value=default_val,
                    source=f"preset:{preset_name}",
                )

    for field_name, default_val in GLOBAL_TERMSHEET_DEFAULTS.items():
        if field_name not in out or out[field_name] is None:
            out[field_name] = default_val
            acc.record_default(
                row_number=row_number,
                bond_id=bond_label,
                field_name=field_name,
                value=default_val,
                source="global",
            )

    # Frequency default depends on coupon_type
    # (never defaults coupon_rate, issue_date, or maturity_date)
    if "frequency" not in out or out["frequency"] is None:
        ctype = str(out.get("coupon_type", "fixed")).lower()
        freq_default = 0 if ctype in ("zero", "tbill_discount") else 2
        out["frequency"] = freq_default
        acc.record_default(
            row_number=row_number,
            bond_id=bond_label,
            field_name="frequency",
            value=freq_default,
            source="global",
        )

    return out


def _format_pydantic_errors(exc: PydanticValidationError) -> list[str]:
    reasons: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = str(err.get("msg", "validation error"))
        if "coupon_rate out of bounds" in msg:
            reasons.append("coupon_rate out of bounds")
        else:
            reasons.append(f"{loc}: {msg}" if loc else msg)
    return reasons


def validate_and_build_row(
    *,
    row_number: int,
    raw_row: dict[str, Any],
    column_mapping: dict[str, str],
    record_kind: RecordKind,
    rate_unit: Literal["auto", "percent", "decimal", "bps"],
    dayfirst: bool,
    explicit_preset: str | None,
    column_decisions: dict[str, ColumnUnitDecision] | None = None,
    acc: ValidationAccumulator,
) -> tuple[TermSheet | None, Quote | None, CurvePoint | None, Bid | None]:
    """Normalise, apply defaults, and validate one raw row; quarantine on any error."""
    acc.rows_read += 1

    if "__parse_error__" in raw_row:
        acc.rows_quarantined += 1
        acc.quarantined_rows.append(
            QuarantinedRow(
                row_number=row_number,
                raw_data=raw_row,
                reasons=[str(raw_row["__parse_error__"])],
                stage="read",
            )
        )
        return None, None, None, None

    raw_canonical: dict[str, Any] = {}
    passthrough: dict[str, Any] = {}
    for raw_key, raw_val in raw_row.items():
        if raw_key in column_mapping:
            raw_canonical[column_mapping[raw_key]] = raw_val
        elif not is_blank(raw_val):
            passthrough[raw_key] = raw_val

    errors: list[str] = []
    norm = _normalise_canonical_fields(
        raw_canonical,
        row_number=row_number,
        rate_unit=rate_unit,
        dayfirst=dayfirst,
        column_decisions=column_decisions or {},
        acc=acc,
        errors=errors,
    )
    if errors:
        acc.rows_quarantined += 1
        acc.quarantined_rows.append(
            QuarantinedRow(
                row_number=row_number,
                raw_data=raw_row,
                reasons=errors,
                stage="normalise",
            )
        )
        return None, None, None, None

    ts: TermSheet | None = None
    qt: Quote | None = None
    cp: CurvePoint | None = None
    bid: Bid | None = None

    try:
        if record_kind in (RecordKind.TERM_SHEET, RecordKind.TERM_SHEET_AND_QUOTE):
            ts_data = {k: v for k, v in norm.items() if k in _TERMSHEET_FIELDS}
            ts_data = _apply_termsheet_defaults(
                ts_data,
                row_number=row_number,
                explicit_preset=explicit_preset,
                acc=acc,
            )

            # Enforce mandatory no-default rules with exact quarantine reasons
            missing_reasons: list[str] = []
            if not ts_data.get("bond_id"):
                missing_reasons.append("missing bond_id")
            if ts_data.get("issue_date") is None:
                missing_reasons.append("missing issue_date")
            if ts_data.get("maturity_date") is None:
                missing_reasons.append("missing maturity_date")
            ctype = str(ts_data.get("coupon_type", "fixed")).lower()
            if ctype in ("fixed", "step_up", "amortising") and ts_data.get("coupon_rate") is None:
                missing_reasons.append("missing coupon_rate")

            if missing_reasons:
                acc.rows_quarantined += 1
                acc.quarantined_rows.append(
                    QuarantinedRow(
                        row_number=row_number,
                        raw_data=raw_row,
                        reasons=missing_reasons,
                        stage="validate_required",
                    )
                )
                return None, None, None, None

            ts_data["passthrough"] = passthrough
            ts = TermSheet.model_validate(ts_data)

            if ts.bond_id in acc.seen_bond_ids:
                if ts.bond_id not in acc._seen_dup_ids:
                    acc._seen_dup_ids.add(ts.bond_id)
                    acc.duplicate_bond_ids.append(ts.bond_id)
                acc.warnings.append(f"Row {row_number}: duplicate bond_id '{ts.bond_id}'")
            acc.seen_bond_ids.add(ts.bond_id)

        if record_kind == RecordKind.QUOTE or (
            record_kind == RecordKind.TERM_SHEET_AND_QUOTE
            and any(
                norm.get(f) is not None
                for f in ("clean_price", "dirty_price", "yield_rate", "spread_bps")
            )
        ):
            qt_data = {k: v for k, v in norm.items() if k in _QUOTE_FIELDS}
            if ts is not None and not qt_data.get("bond_id"):
                qt_data["bond_id"] = ts.bond_id
            qt_data["passthrough"] = passthrough if ts is None else {}
            qt = Quote.model_validate(qt_data)

        if record_kind == RecordKind.CURVE_POINT:
            cp_data = {k: v for k, v in norm.items() if k in _CURVE_FIELDS}
            if "as_of_date" not in cp_data and "trade_date" in norm:
                cp_data["as_of_date"] = norm["trade_date"]
            if "as_of_date" not in cp_data and "settlement_date" in norm:
                cp_data["as_of_date"] = norm["settlement_date"]
            cp_data["passthrough"] = passthrough
            cp = CurvePoint.model_validate(cp_data)

        if record_kind == RecordKind.BID:
            bid_data = {k: v for k, v in norm.items() if k in _BID_FIELDS}
            bid_data["passthrough"] = passthrough
            bid = Bid.model_validate(bid_data)

    except PydanticValidationError as exc:
        acc.rows_quarantined += 1
        acc.quarantined_rows.append(
            QuarantinedRow(
                row_number=row_number,
                raw_data=raw_row,
                reasons=_format_pydantic_errors(exc),
                stage="validate_model",
            )
        )
        return None, None, None, None

    acc.rows_accepted += 1
    return ts, qt, cp, bid
