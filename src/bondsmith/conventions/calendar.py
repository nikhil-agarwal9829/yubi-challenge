"""Holiday calendars loaded strictly from offline pinned CSV files."""

from __future__ import annotations

import csv
from datetime import date, timedelta
from pathlib import Path

from bondsmith.conventions.registry import Registry

CALENDARS_DIR = Path(__file__).resolve().parents[3] / "data" / "reference" / "calendars"


class HolidayCalendar:
    """Weekend + pinned holiday calendar."""

    def __init__(self, name: str, holidays: frozenset[date] | None = None) -> None:
        self.name = name
        self.holidays: frozenset[date] = holidays or frozenset()

    def is_business_day(self, d: date) -> bool:
        """Return True if d is Monday-Friday and not in the holiday set."""
        if d.weekday() >= 5:
            return False
        return d not in self.holidays

    def advance_business_days(self, d: date, days: int) -> date:
        """Advance d by `days` business days (e.g. T+1 settlement)."""
        if days == 0:
            return d
        step = 1 if days > 0 else -1
        remaining = abs(days)
        cur = d
        while remaining > 0:
            cur += timedelta(days=step)
            if self.is_business_day(cur):
                remaining -= 1
        return cur


def _load_holidays_csv(csv_path: Path) -> frozenset[date]:
    if not csv_path.is_file():
        return frozenset()
    dates: set[date] = set()
    with csv_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw = (row.get("date") or "").strip()
            if raw:
                dates.add(date.fromisoformat(raw))
    return frozenset(dates)


CALENDAR_REGISTRY: Registry[HolidayCalendar] = Registry("calendar")

CALENDAR_REGISTRY.register("WeekendsOnly", HolidayCalendar("WeekendsOnly"))
CALENDAR_REGISTRY.register(
    "IN_NSE",
    HolidayCalendar("IN_NSE", _load_holidays_csv(CALENDARS_DIR / "in_nse.csv")),
)
CALENDAR_REGISTRY.register(
    "US_SIFMA",
    HolidayCalendar("US_SIFMA", _load_holidays_csv(CALENDARS_DIR / "us_sifma.csv")),
)
