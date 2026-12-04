"""Yield-curve shock specifications and curve transformation functions."""

from __future__ import annotations

import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bondsmith.curves.bootstrap import bootstrap_curve
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import Curve, CurvePoint, FiniteFloat, PositiveFloat

ShockKind = Literal["parallel", "steepener", "flattener", "butterfly", "spread"]

_BP_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:bps?)?\s*$", re.IGNORECASE)


class CurveShock(BaseModel):
    """Parametric curve or credit-spread shock specification."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    kind: ShockKind = "parallel"
    magnitude_bps: FiniteFloat = 0.0
    spread_widening_bps: FiniteFloat = 0.0
    pivot_tenor_years: PositiveFloat = 5.0


def parse_shock_spec(spec: str) -> CurveShock:
    """Parse shock spec like '+200bp', '-100bp', 'steepener', 'flattener:+75bp', 'spread:+150bp'."""
    raw = spec.strip()
    if not raw:
        raise ValidationError("Empty shock specification")

    m = _BP_RE.match(raw)
    if m:
        mag = float(m.group(1))
        sign = "+" if mag >= 0.0 else ""
        return CurveShock(name=f"parallel_{sign}{mag:g}bp", kind="parallel", magnitude_bps=mag)

    if ":" in raw:
        prefix, arg = raw.split(":", 1)
        kind_l = prefix.strip().lower()
        m_arg = _BP_RE.match(arg)
        if not m_arg:
            raise ValidationError(f"Invalid shock magnitude in spec: {spec!r}")
        mag = float(m_arg.group(1))
    else:
        kind_l = raw.lower()
        mag = 100.0

    if kind_l in ("parallel", "steepener", "flattener", "butterfly"):
        return CurveShock(name=f"{kind_l}_{mag:g}bp", kind=kind_l, magnitude_bps=mag)  # type: ignore[arg-type]
    if kind_l in ("spread", "spread_widening"):
        return CurveShock(
            name=f"spread_{mag:g}bp",
            kind="spread",
            magnitude_bps=0.0,
            spread_widening_bps=mag,
        )
    raise ValidationError(f"Unsupported shock specification: {spec!r}")


def _shock_delta_bps_at_tenor(tenor: float, min_t: float, max_t: float, shock: CurveShock) -> float:
    """Compute zero-rate shock in basis points at a given curve pillar tenor."""
    mag = shock.magnitude_bps
    if shock.kind == "parallel":
        return mag
    if shock.kind == "spread":
        return 0.0

    span = max(1e-6, max_t - min_t)
    pivot = shock.pivot_tenor_years
    if shock.kind == "steepener":
        # -0.5*mag on ultra-short end -> +0.5*mag on ultra-long end, pivoting through 0 around 5Y
        norm = max(-1.0, min(1.0, (tenor - pivot) / max(pivot, max_t - pivot, 1.0)))
        return mag * norm
    if shock.kind == "flattener":
        norm = max(-1.0, min(1.0, (tenor - pivot) / max(pivot, max_t - pivot, 1.0)))
        return -mag * norm
    if shock.kind == "butterfly":
        # Belly (+mag at pivot) vs wings (-0.5*mag at tails)
        dist = abs(tenor - pivot) / (0.5 * span)
        return mag * (1.0 - 1.5 * min(1.0, dist))
    raise ValidationError(f"Unknown shock kind: {shock.kind}")


def apply_shock_to_curve(base_curve: Curve, shock: CurveShock) -> Curve:
    """Return a shocked Curve with updated zero rates and consistent discount factors."""
    if any(p.zero_rate is None or p.discount_factor is None for p in base_curve.points):
        boot = bootstrap_curve(
            base_curve.points,
            interpolation=base_curve.interpolation,
            day_count=base_curve.day_count,
            curve_id=base_curve.curve_id,
            as_of_date=base_curve.as_of_date,
        )
        pts_in = boot.points
    else:
        pts_in = base_curve.points

    tenors = [p.tenor_years for p in pts_in]
    min_t, max_t = min(tenors), max(tenors)

    shocked_pts: list[CurvePoint] = []
    for pt in pts_in:
        dbps = _shock_delta_bps_at_tenor(pt.tenor_years, min_t, max_t, shock)
        z_old = float(pt.zero_rate if pt.zero_rate is not None else 0.0)
        z_new = max(-0.45, z_old + dbps / 10000.0)
        df_new = math.exp(-z_new * pt.tenor_years)
        shocked_pts.append(
            CurvePoint(
                curve_id=f"{base_curve.curve_id}_{shock.name}",
                as_of_date=base_curve.as_of_date,
                tenor=pt.tenor,
                tenor_years=pt.tenor_years,
                par_yield=None,
                zero_rate=z_new,
                discount_factor=df_new,
            )
        )

    return Curve(
        curve_id=f"{base_curve.curve_id}_{shock.name}",
        as_of_date=base_curve.as_of_date,
        interpolation=base_curve.interpolation,
        day_count=base_curve.day_count,
        points=shocked_pts,
    )
