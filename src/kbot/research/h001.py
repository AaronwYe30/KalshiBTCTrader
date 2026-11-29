"""H-001 evaluation (docs/RESEARCH_LOG.md): Model 0 vs last trade price, log loss at fixed checkpoints.

This module evaluates RESEARCH data only (markets passed in must come from holdout.research_split).
The one-time Holdout P evaluation is intentionally not implemented here (D-027).

Per market and checkpoint t = close - offset:
  spot        latest whole-second BRTI value with time <= t
  published   window values (T-60s .. T-1s) with time <= t, and their sum
  sigma_W     realized 1 Hz volatility over (t - W, t] for W in {5, 15, 60} minutes
  p_model_W   Model 0 P(YES)
  p_market    last trade YES price in (t - 60 s, t]  (None => checkpoint excluded from comparisons)
  y           1 if the market settled YES else 0
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from kbot.models.model0 import p_yes, realized_sigma

WINDOWS_MIN = (5, 15, 60)
CLIP = (0.001, 0.999)


def log_loss(p: float, y: int) -> float:
    p = min(max(p, CLIP[0]), CLIP[1])
    return -math.log(p if y == 1 else 1.0 - p)


@dataclass
class Row:
    ticker: str
    day: str                  # UTC day of the market's close, for block bootstrap
    offset_s: int
    y: int
    p_market: float | None
    p_model: dict[int, float] = field(default_factory=dict)   # window minutes -> P(YES)
    note: str | None = None


@dataclass
class Inputs:
    spot: Decimal
    published_sum: Decimal
    published: int
    sigma: dict[int, float]     # window minutes -> realized volatility


def model_inputs(ticks: Callable[[int], Decimal | None], close_ms: int, offset_s: int,
                 windows_min=WINDOWS_MIN) -> tuple[Inputs | None, str | None]:
    """Everything Model 0 may know at checkpoint t = close - offset. Shared by H-001 and H-002."""
    t = close_ms - offset_s * 1000
    # Only values stamped strictly before t are known at t (a value stamped at t arrives ~0.1 s later).
    t_k = (t - 1000) if t % 1000 == 0 else (t - t % 1000)
    spot = None
    for back in range(0, 10):                      # tolerate a few missing seconds
        spot = ticks(t_k - back * 1000)
        if spot is not None:
            break
    if spot is None:
        return None, "no_spot"
    start = close_ms - 60_000
    known_window = range(start, min(t_k + 1000, close_ms), 1000)
    published_vals = [v for ms in known_window if (v := ticks(ms)) is not None]
    if len(published_vals) != len(known_window):
        return None, "window_gap"
    sig = {}
    for w in windows_min:
        series = [v for ms in range(t_k - w * 60_000 + 1000, t_k + 1000, 1000) if (v := ticks(ms)) is not None]
        if len(series) < 0.95 * w * 60:
            return None, f"sigma_gap_{w}"
        sig[w] = realized_sigma(series)
    return Inputs(spot, sum(published_vals, Decimal(0)), len(published_vals), sig), None


def features_at(ticks: Callable[[int], Decimal | None], close_ms: int, offset_s: int, target: Decimal,
                windows_min=WINDOWS_MIN) -> tuple[dict[int, float], str | None]:
    """Model 0 probabilities at checkpoint t for each volatility window."""
    inp, note = model_inputs(ticks, close_ms, offset_s, windows_min)
    if inp is None:
        return {}, note
    return {w: p_yes(inp.spot, target, offset_s, inp.sigma[w], published_sum=inp.published_sum,
                     published=inp.published).p_yes for w in windows_min}, None


@dataclass
class Comparison:
    offset_s: int
    n: int
    n_days: int
    ll_market: float
    ll_model: float
    diff: float                 # market minus model: positive = model better
    ci_low: float
    ci_high: float


def day_block_bootstrap(rows: list[Row], window: int, offset_s: int, level: float = 0.99,
                        resamples: int = 10_000, seed: int = 20261129) -> Comparison | None:
    rs = [r for r in rows if r.offset_s == offset_s and r.p_market is not None and window in r.p_model]
    if not rs:
        return None
    by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])   # sum of differences, count
    for r in rs:
        acc = by_day[r.day]
        acc[0] += log_loss(r.p_market, r.y) - log_loss(r.p_model[window], r.y)
        acc[1] += 1
    days = list(by_day.values())
    total_n = sum(a[1] for a in days)
    diff = sum(a[0] for a in days) / total_n
    rng = random.Random(seed)
    stats = []
    k = len(days)
    for _ in range(resamples):
        s = n = 0.0
        for _ in range(k):
            a = days[rng.randrange(k)]
            s += a[0]
            n += a[1]
        stats.append(s / n)
    stats.sort()
    lo = stats[int((1 - level) / 2 * resamples)]
    hi = stats[min(resamples - 1, int((1 + level) / 2 * resamples))]
    llm = sum(log_loss(r.p_market, r.y) for r in rs) / len(rs)
    llo = sum(log_loss(r.p_model[window], r.y) for r in rs) / len(rs)
    return Comparison(offset_s, len(rs), k, llm, llo, diff, lo, hi)


def select_window(rows: list[Row], windows=WINDOWS_MIN) -> tuple[int, dict[int, float]]:
    """Registered rule: lowest mean log loss pooled over all checkpoints (rows where every window
    is defined, so all windows are scored on the same rows); ties -> 15 min."""
    usable = [r for r in rows if all(w in r.p_model for w in windows)]
    means = {w: (sum(log_loss(r.p_model[w], r.y) for r in usable) / len(usable)) if usable else float("inf")
             for w in windows}
    best = min(means.values())
    winners = [w for w in windows if math.isclose(means[w], best, rel_tol=0, abs_tol=1e-12)]
    return (15 if 15 in winners else winners[0]), means
