"""Probability functions in plain Python: gamma, beta, normal, Bessel and their inverses."""

from __future__ import annotations

import math
from collections.abc import Callable
from statistics import NormalDist

from ..values import CalcError

NORMAL = NormalDist()
_TINY = 1e-300


def gamma_part(a: float, x: float) -> float:
    """Regularized lower incomplete gamma function P(a, x)."""
    if x <= 0:
        return 0.0
    front = math.exp(-x + a * math.log(x) - math.lgamma(a))
    if x < a + 1:
        term = total = 1 / a
        n = a
        while abs(term) > abs(total) * 1e-17:
            n += 1
            term *= x / n
            total += term
        return total * front
    return 1 - front * _fraction(lambda i: (-i * (i - a), x + 1 - a + 2 * i))


def _fraction(step: Callable[[int], tuple[float, float]]) -> float:
    """Continued fraction 1/(b0 + a1/(b1 + …)) by Lentz's method."""
    b = step(0)[1]
    c, d = 1 / _TINY, 1 / b
    result = d
    for i in range(1, 100_000):
        a, b = step(i)
        d = 1 / (a * d + b or _TINY)
        c = b + a / c or _TINY
        result *= c * d
        if abs(c * d - 1) < 1e-16:
            break
    return result


def beta_part(x: float, a: float, b: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    if x > (a + 1) / (a + b + 2):
        return 1 - front * _beta_fraction(1 - x, b, a) / b
    return front * _beta_fraction(x, a, b) / a


def _beta_fraction(x: float, a: float, b: float) -> float:
    c, d = 1.0, 1 / (1 - (a + b) * x / (a + 1) or _TINY)
    result = d
    for m in range(1, 100_000):
        for top in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1 / (1 + top * d or _TINY)
            c = 1 + top / c or _TINY
            result *= c * d
        if abs(c * d - 1) < 1e-16:
            break
    return result


def inverse(rising: Callable[[float], float], target: float, low: float, high: float) -> float:
    """Find x with rising(x) = target. ``high`` grows until it is far enough."""
    while rising(high) < target:
        low, high = high, high * 2
        if high > 1e300:
            raise CalcError("no value has this probability")
    for _ in range(2000):
        middle = (low + high) / 2
        if middle in (low, high):
            break
        if rising(middle) < target:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def student(t: float, freedom: float) -> float:
    """Probability of a value above ``t`` (t ≥ 0) in Student's distribution."""
    return beta_part(freedom / (freedom + t * t), freedom / 2, 0.5) / 2


def fisher_f(x: float, a: float, b: float) -> float:
    """Probability of a value above ``x`` in the F distribution."""
    return beta_part(b / (b + a * x), b / 2, a / 2)


def _simpson(f: Callable[[float], float], end: float, steps: int) -> float:
    h = end / steps
    inner = sum((4 if i % 2 else 2) * f(i * h) for i in range(1, steps))
    return (f(0) + inner + f(end)) * h / 3


def bessel_j(x: float, n: int) -> float:
    steps = 64 + 2 * int(abs(x) + n)
    h = math.pi / steps
    total = (1 + math.cos(n * math.pi)) / 2 + sum(math.cos(n * i * h - x * math.sin(i * h)) for i in range(1, steps))
    return total / steps


def bessel_y(x: float, n: int) -> float:
    def low_order(k: int) -> float:
        sign = -1 if k else 1
        waves = _simpson(lambda t: math.sin(x * math.sin(t) - k * t), math.pi, 4000)
        end = math.asinh(800 / x)
        tail = _simpson(lambda t: (math.exp(k * t) + sign * math.exp(-k * t)) * math.exp(-x * math.sinh(t)), end, 8000)
        return (waves - tail) / math.pi

    before, now = low_order(0), low_order(1)
    if n == 0:
        return before
    for k in range(1, n):
        before, now = now, 2 * k / x * now - before
    return now
