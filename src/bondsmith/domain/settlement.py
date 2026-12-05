"""Deterministic settlement and valuation date resolution (no wall-clock calls)."""

from __future__ import annotations

import os
from datetime import date, timedelta

from bondsmith.domain.errors import ValuationDateError


def resolve_settlement_date_with_source(
    *,
    quote_settlement_date: date | None = None,
    trade_date: date | None = None,
    settlement_days: int = 1,
    cli_valuation_date: date | None = None,
    config_valuation_date: date | None = None,
    curve_as_of_date: date | None = None,
    fallback_valuation_date: date | None = None,
) -> tuple[date, str]:
    """Resolve settlement date and its source strictly from deterministic inputs.

    Resolution order:
    1. quote_settlement_date
    2. trade_date + timedelta(days=settlement_days)
    3. cli_valuation_date (--valuation-date) or BONDSMITH_VALUATION_DATE env var
    4. config_valuation_date (config.yaml in input folder)
    5. curve_as_of_date (curve as_of_date found in input folder)
    6. fallback_valuation_date (bundled default data/sample/config.yaml valuation_date)
    """
    if quote_settlement_date is not None:
        return quote_settlement_date, "quote_settlement"
    if trade_date is not None:
        if settlement_days < 0:
            raise ValuationDateError("settlement_days must be >= 0")
        return trade_date + timedelta(days=settlement_days), "trade_date"
    if cli_valuation_date is not None:
        return cli_valuation_date, "cli_valuation_date"

    env_val = os.getenv("BONDSMITH_VALUATION_DATE", "").strip()
    if env_val:
        try:
            return date.fromisoformat(env_val), "env_valuation_date"
        except ValueError as exc:
            raise ValuationDateError(
                f"Invalid BONDSMITH_VALUATION_DATE '{env_val}': expected YYYY-MM-DD"
            ) from exc

    if config_valuation_date is not None:
        return config_valuation_date, "input_config"
    if curve_as_of_date is not None:
        return curve_as_of_date, "input_curve"
    if fallback_valuation_date is not None:
        return fallback_valuation_date, "bundled_default"

    raise ValuationDateError(
        "Unable to resolve settlement date: provide quote settlement_date, trade_date, "
        "--valuation-date, BONDSMITH_VALUATION_DATE, input config.yaml, curve as_of_date, "
        "or bundled fallback valuation_date."
    )


def resolve_settlement_date(
    *,
    quote_settlement_date: date | None = None,
    trade_date: date | None = None,
    settlement_days: int = 1,
    cli_valuation_date: date | None = None,
    config_valuation_date: date | None = None,
    curve_as_of_date: date | None = None,
    fallback_valuation_date: date | None = None,
) -> date:
    """Resolve settlement date strictly from deterministic inputs (no wall-clock access)."""
    dt, _ = resolve_settlement_date_with_source(
        quote_settlement_date=quote_settlement_date,
        trade_date=trade_date,
        settlement_days=settlement_days,
        cli_valuation_date=cli_valuation_date,
        config_valuation_date=config_valuation_date,
        curve_as_of_date=curve_as_of_date,
        fallback_valuation_date=fallback_valuation_date,
    )
    return dt
