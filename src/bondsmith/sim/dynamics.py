"""Seeded multi-day yield-curve dynamics (Vasicek short-rate and 3-factor PCA shocks)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np

from bondsmith.conventions import CALENDAR_REGISTRY
from bondsmith.curves.nss import NSSModel
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import Curve
from bondsmith.sim.nss_base import DEFAULT_TENORS, sample_par_curve_points


@dataclass(frozen=True)
class CurvePanelDay:
    """Single day snapshot in a simulated term-structure dynamics panel."""

    as_of_date: date
    nss: NSSModel
    curve: Curve


def generate_curve_panel(
    base_nss: NSSModel,
    *,
    n_days: int = 30,
    seed: int = 42,
    mode: Literal["pca", "vasicek"] = "pca",
    calendar: str = "IN_NSE",
) -> list[CurvePanelDay]:
    """Generate a deterministic N-business-day panel of daily yield curves.

    Modes:
    - `pca`: Level (beta0), slope (beta1), curvature (beta2) daily normal shocks
      with mean-reverting AR(1) damping (rho = 0.985).
    - `vasicek`: Exact discrete-time Ornstein-Uhlenbeck short-rate step shifting
      beta1 = r_t - beta0 around theta = beta0 + beta1.
    """
    if n_days < 1:
        raise ValidationError("n_days must be >= 1")
    cal = CALENDAR_REGISTRY.get(calendar)
    rng = np.random.Generator(np.random.PCG64(seed))

    panel: list[CurvePanelDay] = []
    cur_date = base_nss.as_of_date
    b0 = base_nss.beta0
    b1 = base_nss.beta1
    b2 = base_nss.beta2
    b3 = base_nss.beta3

    # Vasicek parameters (daily step dt = 1/252)
    dt = 1.0 / 252.0
    kappa = 0.65
    sigma_r = 0.0085
    r_theta = base_nss.beta0 + base_nss.beta1
    r_cur = r_theta
    rho = 0.985

    for day_idx in range(n_days):
        if day_idx > 0:
            cur_date = cal.advance_business_days(cur_date, 1)
            if mode == "vasicek":
                exp_k = math.exp(-kappa * dt)
                std_v = sigma_r * math.sqrt((1.0 - math.exp(-2.0 * kappa * dt)) / (2.0 * kappa))
                r_cur = r_theta + (r_cur - r_theta) * exp_k + std_v * float(rng.normal(0.0, 1.0))
                b1 = r_cur - b0
            elif mode == "pca":
                z_lvl, z_slp, z_crv = rng.normal(0.0, 1.0, size=3)
                # Daily std ~ 3.5 bp level, 4.5 bp slope, 5.5 bp curvature
                b0 = base_nss.beta0 + rho * (b0 - base_nss.beta0) + 0.00035 * float(z_lvl)
                b1 = base_nss.beta1 + rho * (b1 - base_nss.beta1) + 0.00045 * float(z_slp)
                b2 = base_nss.beta2 + rho * (b2 - base_nss.beta2) + 0.00055 * float(z_crv)
            else:
                raise ValidationError(f"Unknown curve dynamics mode: {mode!r}")

        nss_day = NSSModel(
            as_of_date=cur_date,
            beta0=b0,
            beta1=b1,
            beta2=b2,
            beta3=b3,
            tau1=base_nss.tau1,
            tau2=base_nss.tau2,
        )
        pts = sample_par_curve_points(nss_day, curve_id=f"IN_GSEC_{cur_date.isoformat()}")
        curve_day = Curve(
            curve_id=f"IN_GSEC_{cur_date.isoformat()}",
            as_of_date=cur_date,
            interpolation="monotone_convex",
            day_count="ACT/365F",
            points=pts,
        )
        _ = DEFAULT_TENORS
        panel.append(CurvePanelDay(as_of_date=cur_date, nss=nss_day, curve=curve_day))

    return panel
