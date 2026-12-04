"""Typed exception hierarchy for Bondsmith."""

from __future__ import annotations

from typing import Any


class BondsmithError(Exception):
    """Base exception for all Bondsmith domain, ingestion, and math errors."""


class IngestionError(BondsmithError):
    """Raised when an input file cannot be detected, parsed, or decoded."""


class ValidationError(BondsmithError):
    """Raised when canonical domain invariants or cross-field rules fail."""


class ValuationDateError(BondsmithError):
    """Raised when no deterministic settlement or valuation date can be resolved."""


class ConventionError(BondsmithError):
    """Raised when a day-count, business-day, calendar, or preset key is unknown."""


class ConvergenceError(BondsmithError):
    """Raised when a numerical solver (YTM / Z-spread) fails to converge within tolerance."""

    def __init__(self, message: str, *, diagnostics: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.diagnostics: dict[str, Any] = diagnostics or {}
