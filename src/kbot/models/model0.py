"""Model 0 (SPEC §5.1): the baseline every other model must beat. A HYPOTHESIS, not a proven
model — Stage 3 calibrates and tests it against the market mid. Not used for trading.

Settlement A = mean of the 60 whole-second BRTI values at T-60s..T-1s. With S_t the latest
BRTI value, zero drift and Brownian motion with volatility sigma (price units per sqrt(s)),
each future window value is S_t + sigma*W(d_k), where d_k = seconds from now to that tick.

    E[A]   = (sum of already-published window values + n_remaining * S_t) / 60
    Var[A] = sigma^2 * sum_{i,j} min(d_i, d_j) / 60^2           (exact for discrete ticks)
    P(YES) = P(round2(A) >= K) = P(A >= K - 0.005)              (round half-up; ties -> YES)

Probabilities are floats (model output, not money). Inputs that are money are Decimal.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

HALF_CENT = Decimal("0.005")


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def remaining_offsets(seconds_to_close: float, published: int) -> list[float]:
    """Offsets (s from now) of the window ticks not yet published, ascending. Window ticks are
    at T-60, ..., T-1, i.e. offsets tau-60+k for k = 0..59; the first `published` are known.
    A tick that is due but not yet received counts as offset 0 (known almost surely)."""
    return [max(0.0, seconds_to_close - 60 + k) for k in range(published, 60)]


def sum_min_matrix(d: list[float]) -> float:
    """sum_{i,j} min(d_i, d_j) for ascending d, in O(n)."""
    n = len(d)
    return sum(x * (2 * (n - k) - 1) for k, x in enumerate(d))


@dataclass
class Model0Output:
    p_yes: float
    mean: float
    sd: float
    n_remaining: int


def p_yes(spot: Decimal, target: Decimal, seconds_to_close: float, sigma: float,
          published_sum: Decimal = Decimal(0), published: int = 0) -> Model0Output:
    if not 0 <= published <= 60:
        raise ValueError("published must be in [0, 60]")
    if sigma < 0:
        raise ValueError("sigma must be >= 0")
    d = remaining_offsets(seconds_to_close, published)
    n = len(d)
    mean = (float(published_sum) + n * float(spot)) / 60.0
    var = sigma * sigma * sum_min_matrix(d) / 3600.0
    threshold = float(target - HALF_CENT)
    if var <= 0:
        p = 1.0 if mean >= threshold else 0.0
        return Model0Output(p, mean, 0.0, n)
    sd = math.sqrt(var)
    return Model0Output(1.0 - _phi((threshold - mean) / sd), mean, sd, n)


def realized_sigma(values: list[Decimal]) -> float:
    """Volatility in price units per sqrt(second) from consecutive 1 Hz values."""
    if len(values) < 3:
        raise ValueError("need at least 3 values")
    diffs = [float(b - a) for a, b in zip(values, values[1:], strict=False)]
    mu = sum(diffs) / len(diffs)
    return math.sqrt(sum((x - mu) ** 2 for x in diffs) / (len(diffs) - 1))
