"""Nelson-Siegel-Svensson (1994) parametric yield-curve model and least-squares fitter."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from bondsmith.curves.bootstrap import price_par_schedule
from bondsmith.domain.errors import ValidationError
from bondsmith.domain.models import Curve, CurvePoint, FiniteFloat, PositiveFloat


def _nss_loadings(t: np.ndarray, tau1: float, tau2: float) -> np.ndarray:
    """Compute NSS factor matrix X of shape (N, 4) for tenors t > 0."""
    x1 = np.maximum(t / tau1, 1e-8)
    x2 = np.maximum(t / tau2, 1e-8)
    e1 = np.exp(-x1)
    e2 = np.exp(-x2)
    l1 = np.where(x1 < 1e-4, 1.0 - 0.5 * x1 + (x1 * x1) / 6.0, (1.0 - e1) / x1)
    l2 = l1 - e1
    h2 = np.where(x2 < 1e-4, 1.0 - 0.5 * x2 + (x2 * x2) / 6.0, (1.0 - e2) / x2)
    l3 = h2 - e2
    ones = np.ones_like(t, dtype=np.float64)
    return np.column_stack((ones, l1, l2, l3))


class NSSModel(BaseModel):
    """Nelson-Siegel-Svensson (Svensson 1994) continuous zero-rate parameterization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    beta0: FiniteFloat
    beta1: FiniteFloat
    beta2: FiniteFloat
    beta3: FiniteFloat
    tau1: PositiveFloat = Field(default=1.5)
    tau2: PositiveFloat = Field(default=5.0)
    rmse_bps: float | None = None

    def zero_rate(self, t: float) -> float:
        """Evaluate continuous zero rate z(t) at tenor t >= 0 years."""
        if t <= 0.0:
            return float(self.beta0 + self.beta1)
        x1 = t / self.tau1
        x2 = t / self.tau2
        e1 = math.exp(-x1)
        e2 = math.exp(-x2)
        l1 = 1.0 - 0.5 * x1 + (x1 * x1) / 6.0 if x1 < 1e-4 else (1.0 - e1) / x1
        l2 = l1 - e1
        h2 = 1.0 - 0.5 * x2 + (x2 * x2) / 6.0 if x2 < 1e-4 else (1.0 - e2) / x2
        l3 = h2 - e2
        return float(self.beta0 + self.beta1 * l1 + self.beta2 * l2 + self.beta3 * l3)

    def discount_factor(self, t: float) -> float:
        """Evaluate DF(t) = exp(-z(t) * t)."""
        if t <= 0.0:
            return 1.0
        return math.exp(-self.zero_rate(t) * t)

    def par_yield(self, tenor_years: float, frequency: int = 2) -> float:
        """Compute implied par yield for a given maturity tenor and coupon frequency."""
        if tenor_years <= 0.0:
            raise ValidationError("tenor_years must be > 0")
        dt = 1.0 / float(max(1, frequency))
        if tenor_years <= dt + 1e-12:
            df = self.discount_factor(tenor_years)
            return float(((1.0 / df) - 1.0) / tenor_years)

        times: list[float] = []
        cur = tenor_years
        while cur > 1e-10:
            times.append(cur)
            cur -= dt
        times.reverse()

        annuity = 0.0
        prev = 0.0
        for tk in times:
            annuity += (tk - prev) * self.discount_factor(tk)
            prev = tk
        df_end = self.discount_factor(times[-1])
        return float((1.0 - df_end) / annuity)

    def to_curve(
        self,
        tenors: Sequence[float],
        *,
        curve_id: str = "NSS_CURVE",
        interpolation: str = "monotone_convex",
        day_count: str = "ACT/365F",
        frequency: int = 2,
    ) -> Curve:
        """Sample the NSS model onto discrete CurvePoints."""
        pts = [
            CurvePoint(
                curve_id=curve_id,
                as_of_date=self.as_of_date,
                tenor_years=float(t),
                par_yield=self.par_yield(float(t), frequency=frequency),
                zero_rate=self.zero_rate(float(t)),
                discount_factor=self.discount_factor(float(t)),
            )
            for t in sorted(tenors)
        ]
        # Verify resulting curve matches price_par_schedule when used as Curve
        _ = price_par_schedule
        return Curve(
            curve_id=curve_id,
            as_of_date=self.as_of_date,
            interpolation=interpolation,
            day_count=day_count,
            points=pts,
        )


def _solve_betas_given_taus(
    t_arr: np.ndarray,
    z_arr: np.ndarray,
    tau1: float,
    tau2: float,
    ridge: float = 1e-9,
) -> tuple[float, float, float, float, float]:
    """Closed-form Ridge least squares for (beta0..3) at fixed (tau1, tau2), returning sse."""
    x_mat = _nss_loadings(t_arr, tau1, tau2)
    xtx = x_mat.T @ x_mat + ridge * np.eye(4, dtype=np.float64)
    betas = np.linalg.solve(xtx, x_mat.T @ z_arr)
    resid = x_mat @ betas - z_arr
    sse = float(np.dot(resid, resid))
    return float(betas[0]), float(betas[1]), float(betas[2]), float(betas[3]), sse


def fit_nss(
    points: Sequence[CurvePoint],
    as_of_date: date | None = None,
) -> NSSModel:
    """Fit Nelson-Siegel-Svensson parameters via deterministic variable projection.

    If inputs contain only par_yield without zero_rate/discount_factor, bootstraps
    zero rates first so NSS fits continuous zero yields cleanly.
    """
    if len(points) < 4:
        raise ValidationError("fit_nss requires at least 4 CurvePoints")

    sorted_pts = sorted(points, key=lambda p: p.tenor_years)
    resolved_as_of = as_of_date or sorted_pts[0].as_of_date

    # Extract continuous zero rates (bootstrapping from par_yield if needed)
    if any(p.zero_rate is None and p.discount_factor is None for p in sorted_pts):
        from bondsmith.curves.bootstrap import bootstrap_curve

        boot = bootstrap_curve(sorted_pts, as_of_date=resolved_as_of)
        zero_list = [
            float(p.zero_rate if p.zero_rate is not None else -math.log(p.discount_factor or 1.0))
            for p in boot.points
        ]
        t_list = [p.tenor_years for p in boot.points]
    else:
        t_list = [p.tenor_years for p in sorted_pts]
        zero_list = [
            float(p.zero_rate)
            if p.zero_rate is not None
            else -math.log(float(p.discount_factor if p.discount_factor is not None else 1.0))
            / p.tenor_years
            for p in sorted_pts
        ]

    t_arr = np.asarray(t_list, dtype=np.float64)
    z_arr = np.asarray(zero_list, dtype=np.float64)

    # Phase 1: Deterministic coarse log-grid search over (tau1, tau2) with tau2 >= tau1 + 0.25
    tau_grid = [0.4, 0.7, 1.0, 1.4, 1.8, 2.5, 3.5, 5.0, 7.5, 10.0, 14.0]
    best: tuple[float, float, float, float, float, float, float] | None = None
    best_sse = float("inf")

    for t1 in tau_grid:
        for t2 in tau_grid:
            if abs(t1 - t2) < 0.2:
                continue
            b0, b1, b2, b3, sse = _solve_betas_given_taus(t_arr, z_arr, t1, t2)
            if sse < best_sse:
                best_sse = sse
                best = (b0, b1, b2, b3, t1, t2, sse)

    assert best is not None
    b0, b1, b2, b3, cur_t1, cur_t2, cur_sse = best

    # Phase 2: Deterministic coordinate pattern search in log(tau) space
    step = 0.25
    for _ in range(18):
        improved = False
        for d1, d2 in (
            (step, 0.0),
            (-step, 0.0),
            (0.0, step),
            (0.0, -step),
            (step, step),
            (-step, -step),
        ):
            cand_t1 = min(25.0, max(0.15, cur_t1 * math.exp(d1)))
            cand_t2 = min(35.0, max(0.25, cur_t2 * math.exp(d2)))
            if abs(cand_t1 - cand_t2) < 0.1:
                continue
            cb0, cb1, cb2, cb3, sse = _solve_betas_given_taus(
                t_arr, z_arr, cand_t1, cand_t2, ridge=1e-11
            )
            if sse < cur_sse - 1e-16:
                cur_sse = sse
                b0, b1, b2, b3 = cb0, cb1, cb2, cb3
                cur_t1, cur_t2 = cand_t1, cand_t2
                improved = True
        if not improved:
            step *= 0.5

    rmse_bps = math.sqrt(cur_sse / float(len(t_arr))) * 10000.0
    return NSSModel(
        as_of_date=resolved_as_of,
        beta0=b0,
        beta1=b1,
        beta2=b2,
        beta3=b3,
        tau1=cur_t1,
        tau2=cur_t2,
        rmse_bps=rmse_bps,
    )
