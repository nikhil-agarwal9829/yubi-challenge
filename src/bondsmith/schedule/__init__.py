"""Coupon and principal cash-flow schedule generation."""

from bondsmith.schedule.cashflows import generate_schedule
from bondsmith.schedule.stubs import CouponPeriod, generate_coupon_periods

__all__ = ["CouponPeriod", "generate_coupon_periods", "generate_schedule"]
