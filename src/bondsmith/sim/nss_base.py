"""Seeded Nelson-Siegel-Svensson base yield curve calibrated to Indian G-Sec levels."""

from __future__ import annotations

from datetime import date

from bondsmith.curves.nss import NSSModel
from bondsmith.domain.models import Curve, CurvePoint

DEFAULT_VALUATION_DATE = date(2026, 12, 4)

# Illustrative synthetic sovereign G-Sec tenors (3M..30Y) matching data/reference/SOURCES.md Sec 6
DEFAULT_TENORS: tuple[tuple[str, float], ...] = (
    ("3M", 0.25),
    ("6M", 0.5),
    ("1Y", 1.0),
    ("2Y", 2.0),
    ("3Y", 3.0),
    ("5Y", 5.0),
    ("7Y", 7.0),
    ("10Y", 10.0),
    ("15Y", 15.0),
    ("20Y", 20.0),
    ("30Y", 30.0),
)


def default_gsec_nss(as_of_date: date = DEFAULT_VALUATION_DATE) -> NSSModel:
    """Return an illustrative NSS parameterisation matching Indian G-Sec levels.

    Indicative targets (data/reference/SOURCES.md Sec 6):
      91D ~ 5.95%, 1Y ~ 6.55%, 5Y ~ 7.15%, 10Y ~ 7.32%, 30Y ~ 7.75%.
    Note: Parameters are synthetic illustrative values fitted to the cited corridor.
    """
    return NSSModel(
        as_of_date=as_of_date,
        beta0=0.0792,
        beta1=-0.0225,
        beta2=-0.0085,
        beta3=0.0110,
        tau1=1.35,
        tau2=6.00,
    )


def sample_par_curve_points(
    nss: NSSModel,
    *,
    curve_id: str = "IN_GSEC_BASE",
    tenors: tuple[tuple[str, float], ...] = DEFAULT_TENORS,
    frequency: int = 2,
) -> list[CurvePoint]:
    """Sample par yields, continuous zero rates, and DFs from an NSS model."""
    points: list[CurvePoint] = []
    for label, t_yr in tenors:
        points.append(
            CurvePoint(
                curve_id=curve_id,
                as_of_date=nss.as_of_date,
                tenor=label,
                tenor_years=t_yr,
                par_yield=nss.par_yield(t_yr, frequency=frequency),
                zero_rate=nss.zero_rate(t_yr),
                discount_factor=nss.discount_factor(t_yr),
            )
        )
    return points


def sample_base_curve(
    as_of_date: date = DEFAULT_VALUATION_DATE,
    *,
    interpolation: str = "monotone_convex",
    day_count: str = "30/360_US",
) -> Curve:
    """Build the default bootstrapped synthetic Indian G-Sec Curve."""
    from bondsmith.curves.bootstrap import bootstrap_curve

    nss = default_gsec_nss(as_of_date)
    pts = sample_par_curve_points(nss)
    return bootstrap_curve(
        pts,
        interpolation=interpolation,
        day_count=day_count,
        curve_id="IN_GSEC_BASE",
        as_of_date=as_of_date,
    )
