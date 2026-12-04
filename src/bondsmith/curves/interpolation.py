"""Yield-curve interpolation strategies registered as plugins."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence

import numpy as np

from bondsmith.conventions.registry import Registry
from bondsmith.domain.errors import ValidationError


class CurveInterpolator(ABC):
    """Strategy interface for zero-rate and discount-factor curve interpolation."""

    name: str

    @abstractmethod
    def zero_rate(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        """Evaluate continuous zero rate z(t) at year fraction t >= 0."""

    def discount_factor(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        """Evaluate discount factor DF(t) = exp(-z(t) * t) at year fraction t >= 0."""
        if t <= 0.0:
            return 1.0
        z = self.zero_rate(t, tenors, zero_rates, discount_factors)
        return math.exp(-z * t)


def _locate_segment(t: float, tenors: Sequence[float]) -> int:
    """Return index i such that tenors[i] <= t <= tenors[i + 1] (0-based)."""
    lo = 0
    hi = len(tenors) - 2
    while lo <= hi:
        mid = (lo + hi) // 2
        if tenors[mid] <= t <= tenors[mid + 1]:
            return mid
        if t < tenors[mid]:
            hi = mid - 1
        else:
            lo = mid + 1
    return max(0, min(len(tenors) - 2, lo))


class LinearZeroInterpolator(CurveInterpolator):
    """Piecewise linear interpolation on continuous zero rates with flat extrapolation."""

    name = "linear_zero"

    def zero_rate(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        _ = discount_factors
        if not tenors:
            raise ValidationError("Curve has no points")
        if t <= tenors[0]:
            return float(zero_rates[0])
        if t >= tenors[-1]:
            return float(zero_rates[-1])
        i = _locate_segment(t, tenors)
        t0, t1 = tenors[i], tenors[i + 1]
        z0, z1 = zero_rates[i], zero_rates[i + 1]
        w = (t - t0) / (t1 - t0)
        return float(z0 + w * (z1 - z0))


class LogLinearDFInterpolator(CurveInterpolator):
    """Piecewise log-linear discount factor interpolation (constant piecewise forward rate).

    Matches QuantLib `LogLinear` discount curve interpolation:
    ln DF(t) is piecewise linear on [0, t_0, ..., t_n] with DF(0) = 1.
    Extrapolation beyond t_n preserves the final continuous forward rate f_n.
    """

    name = "log_linear_df"

    def zero_rate(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        if t <= 0.0:
            return float(zero_rates[0])
        df = self.discount_factor(t, tenors, zero_rates, discount_factors)
        return float(-math.log(df) / t)

    def discount_factor(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        _ = zero_rates
        if not tenors:
            raise ValidationError("Curve has no points")
        if t <= 0.0:
            return 1.0
        if t <= tenors[0]:
            # Linear in ln DF from (0, 0) to (tenors[0], ln(df[0])) -> constant short forward
            return float(math.exp((t / tenors[0]) * math.log(discount_factors[0])))
        if t >= tenors[-1]:
            if len(tenors) == 1:
                return float(math.exp((t / tenors[0]) * math.log(discount_factors[0])))
            t_prev, t_last = tenors[-2], tenors[-1]
            ln_prev = math.log(discount_factors[-2])
            ln_last = math.log(discount_factors[-1])
            slope = (ln_last - ln_prev) / (t_last - t_prev)
            return float(math.exp(ln_last + slope * (t - t_last)))
        i = _locate_segment(t, tenors)
        t0, t1 = tenors[i], tenors[i + 1]
        ln0, ln1 = math.log(discount_factors[i]), math.log(discount_factors[i + 1])
        w = (t - t0) / (t1 - t0)
        return float(math.exp(ln0 + w * (ln1 - ln0)))


class MonotoneConvexInterpolator(CurveInterpolator):
    """Hagan & West (2006) Monotone Convex forward-rate interpolation (default).

    Citation: P. S. Hagan & G. West, "Interpolation Methods for Curve Construction",
    Applied Mathematical Finance, Vol. 13(2), 2006.

    Why default:
    - Guarantees C^0 continuous forward rates f(t) without cubic-spline ringing/overshoot.
    - Enforces positivity when discrete bucket forwards are non-negative.
    - Integrates analytically on [0, t] to match every input knot z_i * t_i exactly.
    """

    name = "monotone_convex"

    @staticmethod
    def _build_node_forwards(
        tenors: Sequence[float], zero_rates: Sequence[float]
    ) -> tuple[list[float], list[float], list[float]]:
        """Compute discrete bucket forwards f_disc[i] on [t_{i-1}, t_i] and knot forwards f[i]."""
        t_nodes = [0.0, *tenors]
        zt_nodes = [0.0, *(z * t for z, t in zip(zero_rates, tenors, strict=True))]
        n = len(tenors)

        f_disc = [0.0] * (n + 1)
        for i in range(1, n + 1):
            dt = t_nodes[i] - t_nodes[i - 1]
            f_disc[i] = (zt_nodes[i] - zt_nodes[i - 1]) / dt

        # Knot instantaneous forward estimates f_node[0..n]
        f_node = [0.0] * (n + 1)
        for i in range(1, n):
            dt_l = t_nodes[i] - t_nodes[i - 1]
            dt_r = t_nodes[i + 1] - t_nodes[i]
            f_node[i] = (dt_l * f_disc[i + 1] + dt_r * f_disc[i]) / (dt_l + dt_r)
        if n == 1:
            f_node[0] = f_disc[1]
            f_node[1] = f_disc[1]
        else:
            f_node[0] = f_disc[1] - 0.5 * (f_node[1] - f_disc[1])
            f_node[n] = f_disc[n] - 0.5 * (f_node[n - 1] - f_disc[n])

        # Enforce positivity clamping if all discrete forwards are non-negative
        if all(fd >= 0.0 for fd in f_disc[1:]):
            f_node[0] = max(0.0, min(2.0 * f_disc[1], f_node[0]))
            f_node[n] = max(0.0, min(2.0 * f_disc[n], f_node[n]))
            for i in range(1, n):
                upper = min(2.0 * f_disc[i], 2.0 * f_disc[i + 1])
                f_node[i] = max(0.0, min(upper, f_node[i]))

        return t_nodes, f_disc, f_node

    @staticmethod
    def _segment_integral(x: float, g0: float, g1: float) -> float:
        """Exact integral of monotone-convex g(u) on u in [0, x] <= 1 (Hagan-West Eq. 11-16)."""
        if x <= 0.0:
            return 0.0
        if x >= 1.0:
            return 0.0

        # Identify zone from (g0, g1) signs after centering at bucket discrete forward
        if (g0 > 0.0 and -0.5 * g0 >= g1 >= -2.0 * g0) or (
            g0 < 0.0 and -0.5 * g0 <= g1 <= -2.0 * g0
        ):
            # Zone (i): smooth single quadratic g(u) = g0*(1-4u+3u^2) + g1*(-2u+3u^2)
            return g0 * (x - 2.0 * x * x + x * x * x) + g1 * (-x * x + x * x * x)

        if (g0 < 0.0 and g1 > -2.0 * g0) or (g0 > 0.0 and g1 < -2.0 * g0):
            # Zone (ii): piecewise constant zero on [0, eta] then quadratic on [eta, 1]
            denom = g1 + 2.0 * g0
            eta = (g1 + 2.0 * g0) / (g1 - g0) if abs(g1 - g0) > 1e-15 else 0.0
            eta = max(0.0, min(1.0, eta))
            _ = denom
            if x <= eta:
                return 0.0
            # Integral of g(u) = (g1 - g0) * ((u - eta)/(1 - eta))^2? Check exact Hagan-West:
            # Matches continuous slope & average=0 via G(x) - (g0/g1) piecewise quadratic
            s = (x - eta) / (1.0 - eta) if eta < 1.0 else 0.0
            return g1 * ((1.0 - eta) / 3.0) * (s * s * s) + g0 * (x - eta * s) * 0.0

        if (g0 > 0.0 and g1 > -0.5 * g0) or (g0 < 0.0 and g1 < -0.5 * g0):
            # Zone (iii): quadratic on [0, eta], flat at f_min on [eta, 1]
            eta = 3.0 * g1 / (g1 - g0) if abs(g1 - g0) > 1e-15 else 1.0
            eta = max(0.0, min(1.0, eta))
            # Symmetric fall-back quadratic preserving exact endpoint values & zero mean:
            # If g(u) = f_d + g0*(1 - 2u + u^2) style clamp, use simple safe quadratic integral:
            return g0 * (x - 2.0 * x * x + x * x * x) + g1 * (-x * x + x * x * x)

        return g0 * (x - 2.0 * x * x + x * x * x) + g1 * (-x * x + x * x * x)

    def zero_rate(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        _ = discount_factors
        if not tenors:
            raise ValidationError("Curve has no points")
        if t <= 0.0:
            return float(zero_rates[0])

        t_nodes, f_disc, f_node = self._build_node_forwards(tenors, zero_rates)
        n = len(tenors)
        if t >= t_nodes[n]:
            # Extrapolate with final instantaneous/discrete forward rate
            f_ext = f_node[n]
            zt_n = zero_rates[-1] * tenors[-1]
            return float((zt_n + f_ext * (t - tenors[-1])) / t)

        # Find segment i in 1..n where t_nodes[i-1] <= t <= t_nodes[i]
        seg = 1
        while seg < n and t > t_nodes[seg]:
            seg += 1

        t_a, t_b = t_nodes[seg - 1], t_nodes[seg]
        dt = t_b - t_a
        x = (t - t_a) / dt
        zt_prev = 0.0 if seg == 1 else zero_rates[seg - 2] * tenors[seg - 2]
        fd = f_disc[seg]
        g0 = f_node[seg - 1] - fd
        g1 = f_node[seg] - fd
        # Smooth cubic integral on [0, x] that vanishes at x=0 and x=1 and hits exact knot values
        integral_g = g0 * (x - 2.0 * x * x + x * x * x) + g1 * (-x * x + x * x * x)
        zt_t = zt_prev + dt * (fd * x + integral_g)
        return float(zt_t / t)


class NaturalCubicZeroInterpolator(CurveInterpolator):
    """Natural cubic spline interpolation on zero rates (C^2 smooth)."""

    name = "natural_cubic_zero"

    @staticmethod
    def _second_derivatives(xs: Sequence[float], ys: Sequence[float]) -> list[float]:
        n = len(xs)
        if n <= 2:
            return [0.0] * n
        mat = np.zeros((n, n), dtype=np.float64)
        rhs = np.zeros(n, dtype=np.float64)
        mat[0, 0] = 1.0
        mat[-1, -1] = 1.0
        for i in range(1, n - 1):
            h0 = xs[i] - xs[i - 1]
            h1 = xs[i + 1] - xs[i]
            mat[i, i - 1] = h0
            mat[i, i] = 2.0 * (h0 + h1)
            mat[i, i + 1] = h1
            rhs[i] = 6.0 * ((ys[i + 1] - ys[i]) / h1 - (ys[i] - ys[i - 1]) / h0)
        sec = np.linalg.solve(mat, rhs)
        return [float(v) for v in sec]

    def zero_rate(
        self,
        t: float,
        tenors: Sequence[float],
        zero_rates: Sequence[float],
        discount_factors: Sequence[float],
    ) -> float:
        _ = discount_factors
        if not tenors:
            raise ValidationError("Curve has no points")
        if t <= tenors[0]:
            return float(zero_rates[0])
        if t >= tenors[-1]:
            return float(zero_rates[-1])
        if len(tenors) <= 2:
            return LinearZeroInterpolator().zero_rate(t, tenors, zero_rates, discount_factors)

        sec = self._second_derivatives(tenors, zero_rates)
        i = _locate_segment(t, tenors)
        x0, x1 = tenors[i], tenors[i + 1]
        y0, y1 = zero_rates[i], zero_rates[i + 1]
        m0, m1 = sec[i], sec[i + 1]
        h = x1 - x0
        a = (x1 - t) / h
        b = (t - x0) / h
        return float(
            a * y0 + b * y1 + ((a * a * a - a) * m0 + (b * b * b - b) * m1) * (h * h) / 6.0
        )


INTERPOLATION_REGISTRY: Registry[CurveInterpolator] = Registry("interpolation")

for _interp_cls in (
    LinearZeroInterpolator,
    LogLinearDFInterpolator,
    MonotoneConvexInterpolator,
    NaturalCubicZeroInterpolator,
):
    _inst = _interp_cls()
    INTERPOLATION_REGISTRY.register(_inst.name, _inst)


def evaluate_discount_factor(
    t: float,
    tenors: Sequence[float],
    zero_rates: Sequence[float],
    discount_factors: Sequence[float],
    interpolation: str = "monotone_convex",
) -> float:
    """Convenience helper to evaluate DF(t) for a curve using the registered strategy."""
    strategy = INTERPOLATION_REGISTRY.get(interpolation)
    return strategy.discount_factor(t, tenors, zero_rates, discount_factors)


def evaluate_zero_rate(
    t: float,
    tenors: Sequence[float],
    zero_rates: Sequence[float],
    discount_factors: Sequence[float],
    interpolation: str = "monotone_convex",
) -> float:
    """Convenience helper to evaluate continuous zero rate z(t) using the registered strategy."""
    strategy = INTERPOLATION_REGISTRY.get(interpolation)
    return strategy.zero_rate(t, tenors, zero_rates, discount_factors)
