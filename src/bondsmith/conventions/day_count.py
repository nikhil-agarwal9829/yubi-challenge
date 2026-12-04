"""Day-count fraction strategies (ISDA 2006 & ICMA Rule 251)."""

from __future__ import annotations

import calendar
from abc import ABC, abstractmethod
from datetime import date

from bondsmith.conventions.registry import Registry

_MONTH_DAYS = (0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _days_in_month(year: int, month: int) -> int:
    if month == 2 and (year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)):
        return 29
    return _MONTH_DAYS[month]


def add_months(d: date, months: int, *, end_of_month: bool = False) -> date:
    """Shift date `d` by `months` (positive or negative), clamping to month-end."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    year, month0 = divmod(total_months, 12)
    month = month0 + 1
    last_day = _days_in_month(year, month)
    if end_of_month and d.day == _days_in_month(d.year, d.month):
        return date(year, month, last_day)
    return date(year, month, min(d.day, last_day))


class DayCountConvention(ABC):
    """Abstract base strategy for fixed-income day-count conventions."""

    name: str

    @abstractmethod
    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        """Compute accrual year fraction over [start, end)."""

    def day_count(self, start: date, end: date) -> int:
        """Return actual or convention day count between start and end."""
        return (end - start).days


DAY_COUNT_REGISTRY: Registry[DayCountConvention] = Registry("day_count")


class Actual365Fixed(DayCountConvention):
    """ACT/365 Fixed (ISDA 2006 §4.16(d)): DCF = (end - start).days / 365."""

    name = "ACT/365F"

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        return (end - start).days / 365.0


class Actual360(DayCountConvention):
    """ACT/360 (ISDA 2006 §4.16(e)): DCF = (end - start).days / 360."""

    name = "ACT/360"

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        return (end - start).days / 360.0


class Thirty360US(DayCountConvention):
    """30/360 US Bond Basis (ISDA 2006 §4.16(f)).

    If D1 == 31 -> D1 = 30.
    If D2 == 31 and D1 >= 30 -> D2 = 30.
    DCF = (360*(Y2 - Y1) + 30*(M2 - M1) + (D2 - D1)) / 360.
    """

    name = "30/360_US"

    def day_count(self, start: date, end: date) -> int:
        d1, m1, y1 = start.day, start.month, start.year
        d2, m2, y2 = end.day, end.month, end.year
        if d1 == 31:
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        return self.day_count(start, end) / 360.0


class Thirty360USSIA(DayCountConvention):
    """30/360 US SIA (with end-of-February rule, matches QuantLib Thirty360.USA).

    If D1 is last day of Feb (and D2 is last day of Feb -> D2=30), D1=30;
    then if D1 == 31 -> D1=30; if D2 == 31 and D1 >= 30 -> D2=30.
    """

    name = "30/360_US_SIA"

    @staticmethod
    def _is_last_day_of_feb(d: date) -> bool:
        return d.month == 2 and d.day == calendar.monthrange(d.year, 2)[1]

    def day_count(self, start: date, end: date) -> int:
        d1, m1, y1 = start.day, start.month, start.year
        d2, m2, y2 = end.day, end.month, end.year
        eom1 = self._is_last_day_of_feb(start)
        eom2 = self._is_last_day_of_feb(end)
        if eom1 and eom2:
            d2 = 30
        if eom1:
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
        return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        return self.day_count(start, end) / 360.0


class Thirty360Eurobond(DayCountConvention):
    """30E/360 Eurobond Basis (ISDA 2006 §4.16(g)).

    If D1 == 31 -> D1 = 30; if D2 == 31 -> D2 = 30.
    """

    name = "30E/360"

    def day_count(self, start: date, end: date) -> int:
        d1 = 30 if start.day == 31 else start.day
        d2 = 30 if end.day == 31 else end.day
        return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        return self.day_count(start, end) / 360.0


class ActualActualISDA(DayCountConvention):
    """ACT/ACT ISDA (ISDA 2006 §4.16(b)): splits interval by calendar year.

    DCF = sum over spanned years y of (days_in_year_y / (366 if isleap(y) else 365)).
    """

    name = "ACT/ACT_ISDA"

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = (ref_start, ref_end, freq)
        if start == end:
            return 0.0
        if start > end:
            return -self.year_fraction(end, start)

        if start.year == end.year:
            denom = 366.0 if calendar.isleap(start.year) else 365.0
            return (end - start).days / denom

        total = 0.0
        cur = start
        for yr in range(start.year, end.year + 1):
            yr_end = date(yr + 1, 1, 1)
            seg_end = end if end < yr_end else yr_end
            if seg_end > cur:
                denom = 366.0 if calendar.isleap(yr) else 365.0
                total += (seg_end - cur).days / denom
                cur = seg_end
        return total


class ActualActualICMA(DayCountConvention):
    """ACT/ACT ICMA / ISMA (ICMA Rule 251; QuantLib ActualActual.ISMA).

    DCF = actual_days / (freq * ref_period_days) per notional coupon period.
    Splits multi-period or long-stub intervals into notional periods of 12/freq months.
    """

    name = "ACT/ACT_ICMA"

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        if start == end:
            return 0.0
        if start > end:
            return -self.year_fraction(end, start, ref_start=ref_start, ref_end=ref_end, freq=freq)

        eff_freq = freq if freq > 0 else 1
        months = 12 // eff_freq

        r_start = ref_start if ref_start is not None else start
        r_end = ref_end if ref_end is not None else add_months(r_start, months)

        if r_end <= r_start:
            r_end = add_months(r_start, months)

        # Single-period fast path (regular coupon or short stub inside [r_start, r_end])
        if start >= r_start and end <= r_end:
            ref_days = (r_end - r_start).days
            return (end - start).days / (eff_freq * ref_days)

        # Long stub / multi-period notional splitting
        total = 0.0
        # Walk notional periods covering [start, end)
        cur_ref_start = r_start
        cur_ref_end = r_end
        while cur_ref_start > start:
            cur_ref_end = cur_ref_start
            cur_ref_start = add_months(cur_ref_end, -months)

        while cur_ref_start < end:
            sub_start = max(start, cur_ref_start)
            sub_end = min(end, cur_ref_end)
            if sub_end > sub_start:
                ref_days = (cur_ref_end - cur_ref_start).days
                total += (sub_end - sub_start).days / (eff_freq * ref_days)
            cur_ref_start = cur_ref_end
            cur_ref_end = add_months(cur_ref_start, months)

        return total


class Actual365Leap(DayCountConvention):
    """ACT/365L (ISDA 2006 §4.16(d)): 366 if Feb 29 falls in period (annual) or leap year."""

    name = "ACT/365L"

    @staticmethod
    def _contains_feb29(start: date, end: date) -> bool:
        for yr in range(start.year, end.year + 1):
            if calendar.isleap(yr):
                feb29 = date(yr, 2, 29)
                if start < feb29 <= end:
                    return True
        return False

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        ref_start: date | None = None,
        ref_end: date | None = None,
        freq: int = 2,
    ) -> float:
        _ = ref_start
        if start == end:
            return 0.0
        if start > end:
            return -self.year_fraction(end, start, ref_end=ref_end, freq=freq)

        anchor_end = ref_end if ref_end is not None else end
        if freq == 1:
            is_leap = self._contains_feb29(start, anchor_end)
        else:
            is_leap = calendar.isleap(anchor_end.year)
        denom = 366.0 if is_leap else 365.0
        return (end - start).days / denom


for _cls in (
    Actual365Fixed,
    Actual360,
    Thirty360US,
    Thirty360USSIA,
    Thirty360Eurobond,
    ActualActualISDA,
    ActualActualICMA,
    Actual365Leap,
):
    _instance = _cls()
    DAY_COUNT_REGISTRY.register(_instance.name, _instance)
