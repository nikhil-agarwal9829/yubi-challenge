"""Deterministic LRU cash-flow schedule cache keyed by canonical TermSheet hash."""

from __future__ import annotations

from collections import OrderedDict
from datetime import date
from threading import RLock
from typing import Any

from bondsmith.domain.models import TermSheet
from bondsmith.output import canonical_json_bytes, sha256_hex
from bondsmith.pricing.scalar import extract_remaining_cashflows_and_times

CachedCashFlows = tuple[tuple[float, ...], tuple[float, ...], float]
FastScheduleKey = tuple[Any, ...]


def _fast_schedule_key(bond: TermSheet, settlement_date: date) -> FastScheduleKey:
    """Zero-JSON immutable tuple key for high-throughput in-memory ScheduleCache lookup."""
    steps = (
        tuple((s.effective_date, s.rate) for s in bond.coupon_steps) if bond.coupon_steps else None
    )
    amort = (
        tuple((a.date, a.principal_pct) for a in bond.amortisation_schedule)
        if bond.amortisation_schedule
        else None
    )
    return (
        bond.face_value,
        bond.redemption_value,
        bond.issue_date,
        bond.dated_date,
        bond.first_coupon_date,
        bond.penultimate_coupon_date,
        bond.maturity_date,
        bond.coupon_type,
        bond.coupon_rate,
        steps,
        bond.frequency,
        bond.day_count,
        bond.business_day_convention,
        bond.calendar,
        bond.end_of_month,
        bond.ex_coupon_days,
        amort,
        settlement_date,
    )


def term_sheet_pricing_key(bond: TermSheet, settlement_date: date) -> str:
    """Compute a stable SHA-256 cache key from pricing-relevant TermSheet fields + settlement."""
    payload = {
        "face_value": bond.face_value,
        "redemption_value": bond.redemption_value,
        "issue_date": bond.issue_date.isoformat(),
        "dated_date": bond.dated_date.isoformat() if bond.dated_date is not None else None,
        "first_coupon_date": (
            bond.first_coupon_date.isoformat() if bond.first_coupon_date is not None else None
        ),
        "penultimate_coupon_date": (
            bond.penultimate_coupon_date.isoformat()
            if bond.penultimate_coupon_date is not None
            else None
        ),
        "maturity_date": bond.maturity_date.isoformat(),
        "coupon_type": bond.coupon_type.value,
        "coupon_rate": bond.coupon_rate,
        "coupon_steps": (
            [{"d": s.effective_date.isoformat(), "r": s.rate} for s in bond.coupon_steps]
            if bond.coupon_steps
            else None
        ),
        "frequency": bond.frequency,
        "day_count": bond.day_count,
        "business_day_convention": bond.business_day_convention,
        "calendar": bond.calendar,
        "end_of_month": bond.end_of_month,
        "ex_coupon_days": bond.ex_coupon_days,
        "amortisation_schedule": (
            [{"d": a.date.isoformat(), "p": a.principal_pct} for a in bond.amortisation_schedule]
            if bond.amortisation_schedule
            else None
        ),
        "settlement_date": settlement_date.isoformat(),
    }
    return sha256_hex(canonical_json_bytes(payload))


class ScheduleCache:
    """Bounded thread-safe LRU cache storing precomputed (times, amounts, accrued) per bond."""

    def __init__(self, max_entries: int = 65536) -> None:
        self._max_entries = max(1, max_entries)
        self._entries: OrderedDict[FastScheduleKey, CachedCashFlows] = OrderedDict()
        self._lock = RLock()
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        """Clear cached schedules and reset hit/miss counters."""
        with self._lock:
            self._entries.clear()
            self.hits = 0
            self.misses = 0

    def get_or_compute(self, bond: TermSheet, settlement_date: date) -> CachedCashFlows:
        """Return cached (times, amounts, accrued) or compute via scalar schedule engine."""
        key = _fast_schedule_key(bond, settlement_date)
        with self._lock:
            cached = self._entries.get(key)
            if cached is not None:
                self._entries.move_to_end(key)
                self.hits += 1
                return cached

        times, amounts, accrued = extract_remaining_cashflows_and_times(bond, settlement_date)
        entry: CachedCashFlows = (tuple(times), tuple(amounts), float(accrued))
        with self._lock:
            existing = self._entries.get(key)
            if existing is not None:
                self._entries.move_to_end(key)
                self.hits += 1
                return existing
            self.misses += 1
            self._entries[key] = entry
            if len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)
        return entry


SCHEDULE_CACHE = ScheduleCache()


def get_cached_cashflow_times(
    bond: TermSheet,
    settlement_date: date,
    *,
    use_cache: bool = True,
) -> tuple[list[float], list[float], float]:
    """Retrieve (times, amounts, accrued), using SCHEDULE_CACHE when enabled."""
    if not use_cache:
        return extract_remaining_cashflows_and_times(bond, settlement_date)
    times_t, amounts_t, accrued = SCHEDULE_CACHE.get_or_compute(bond, settlement_date)
    return list(times_t), list(amounts_t), accrued
