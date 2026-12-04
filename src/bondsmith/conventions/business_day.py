"""Business-day adjustment strategies (ISDA 2006 §4.12)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, timedelta

from bondsmith.conventions.calendar import HolidayCalendar
from bondsmith.conventions.registry import Registry


class BusinessDayConvention(ABC):
    """Abstract strategy for adjusting non-business payment dates."""

    name: str

    @abstractmethod
    def adjust(self, d: date, cal: HolidayCalendar) -> date:
        """Adjust date `d` according to holiday calendar `cal`."""


BDC_REGISTRY: Registry[BusinessDayConvention] = Registry("business_day")


class UnadjustedBDC(BusinessDayConvention):
    """Unadjusted: returns date unchanged."""

    name = "Unadjusted"

    def adjust(self, d: date, cal: HolidayCalendar) -> date:
        _ = cal
        return d


class FollowingBDC(BusinessDayConvention):
    """Following (ISDA 2006 §4.12(i)): roll forward to next business day."""

    name = "Following"

    def adjust(self, d: date, cal: HolidayCalendar) -> date:
        cur = d
        while not cal.is_business_day(cur):
            cur += timedelta(days=1)
        return cur


class PrecedingBDC(BusinessDayConvention):
    """Preceding (ISDA 2006 §4.12(iii)): roll backward to prior business day."""

    name = "Preceding"

    def adjust(self, d: date, cal: HolidayCalendar) -> date:
        cur = d
        while not cal.is_business_day(cur):
            cur -= timedelta(days=1)
        return cur


class ModifiedFollowingBDC(BusinessDayConvention):
    """Modified Following (ISDA 2006 §4.12(ii)): roll next, or prior if crossing month."""

    name = "ModifiedFollowing"

    def adjust(self, d: date, cal: HolidayCalendar) -> date:
        cur = d
        while not cal.is_business_day(cur):
            cur += timedelta(days=1)
        if cur.month != d.month:
            cur = d
            while not cal.is_business_day(cur):
                cur -= timedelta(days=1)
        return cur


for _cls in (UnadjustedBDC, FollowingBDC, ModifiedFollowingBDC, PrecedingBDC):
    _inst = _cls()
    BDC_REGISTRY.register(_inst.name, _inst)
