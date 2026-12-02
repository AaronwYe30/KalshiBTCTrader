"""Market calibration study (D-033): is the market's own price systematically off?

For every research-period market and checkpoint (600/300/120/60/30 s before close), take the last
trade price before the checkpoint as the market's probability of YES, and compare it with how often
YES actually won, by price bucket. Descriptive only, research period P only (markets closing
2026-09-23 -> 2026-10-31); holdout markets never pass `research_split`.

For each (checkpoint, bucket) it reports:
  n, mean price, YES win rate, gap = win rate - mean price, a day-block bootstrap CI of the gap,
  the taker fee per contract at that price (0.07 * p * (1 - p)), and the gap left after the fee
  on the side the gap favours (buy YES if gap > 0, buy NO if gap < 0).

Limits (stated in every report):
  * The last trade price is not an executable price. Buying pays the ask, which is above the last
    trade by up to the spread. Spread is not known for this period, so "after fee" is an UPPER
    bound on what a taker could earn. December recordings (D-037) measure the real spread.
  * Many cells are tested (checkpoints x buckets). At 99% about 1 in 100 cells will look
    significant by chance; the report prints the count expected by chance next to the count found.
  * Anything promising is a candidate to pre-register for Holdout E, not a result.
"""
from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from kbot.research.holdout import research_split
from kbot.research.labels import load_markets_file
from kbot.research.trades import OFFSETS_S, load_cache

# Finer buckets at the extremes, where the fee is smallest and favourite-longshot effects show up.
EDGES = (0.0, 0.02, 0.05, 0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95, 0.98, 1.0000001)
TAKER_RATE = 0.07


def taker_fee(p: float) -> float:
    """Per-contract taker fee before rounding (SPEC §3.6)."""
    return TAKER_RATE * p * (1.0 - p)


def bucket_of(p: float, edges=EDGES) -> int | None:
    for i in range(len(edges) - 1):
        if edges[i] <= p < edges[i + 1]:
            return i
    return None


def bucket_label(i: int, edges=EDGES) -> str:
    hi = min(edges[i + 1], 1.0)
    return f"{edges[i]:.2f}-{hi:.2f}"


@dataclass(frozen=True)
class Obs:
    ticker: str
    day: str          # UTC close date, the bootstrap block
    offset_s: int
    price: float      # last trade YES price before the checkpoint
    y: int            # 1 if YES won


@dataclass
class Cell:
    offset_s: int
    bucket: str
    n: int
    days: int
    mean_price: float
    win_rate: float
    gap: float
    ci_lo: float
    ci_hi: float
    significant: bool
    side: str             # "YES" if the gap favours buying YES, else "NO"
    fee: float            # taker fee per contract at the mean price
    after_fee: float      # |gap| - fee: upper bound per contract before spread


def build_obs(markets: list[dict], trades: dict, offsets=OFFSETS_S) -> tuple[list[Obs], dict]:
    """markets: API market dicts with ticker, close_time, result. trades: load_cache() output."""
    def close_ms(m: dict) -> int:
        return int(datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp() * 1000)

    ms = [m for m in markets if m.get("result") in ("yes", "no")]
    ms = research_split(ms, close_ms)
    notes = defaultdict(int)
    out: list[Obs] = []
    for m in ms:
        day = datetime.fromtimestamp(close_ms(m) / 1000, tz=UTC).strftime("%Y-%m-%d")
        y = 1 if m["result"] == "yes" else 0
        for off in offsets:
            rec = trades.get((m["ticker"], off))
            if rec is None or rec.get("yes_price") in (None, ""):
                notes["no_trade"] += 1
                continue
            out.append(Obs(m["ticker"], day, off, float(rec["yes_price"]), y))
    notes["markets"] = len(ms)
    notes["obs"] = len(out)
    return out, dict(notes)


def _bootstrap_gap(obs: list[Obs], level: float, resamples: int, seed: int) -> tuple[float, float, float, int]:
    by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
    for o in obs:
        a = by_day[o.day]
        a[0] += o.y - o.price
        a[1] += 1
    days = list(by_day.values())
    n = sum(a[1] for a in days)
    gap = sum(a[0] for a in days) / n
    rng = random.Random(seed)
    k = len(days)
    stats = []
    for _ in range(resamples):
        s = c = 0.0
        for _ in range(k):
            a = days[rng.randrange(k)]
            s += a[0]
            c += a[1]
        stats.append(s / c)
    stats.sort()
    lo = stats[int((1 - level) / 2 * resamples)]
    hi = stats[min(resamples - 1, int((1 + level) / 2 * resamples))]
    return gap, lo, hi, k


def calibrate(obs: list[Obs], level: float = 0.99, resamples: int = 5_000, min_n: int = 30,
              seed: int = 20261201, offsets=OFFSETS_S) -> list[Cell]:
    groups: dict[tuple[int, int], list[Obs]] = defaultdict(list)
    for o in obs:
        b = bucket_of(o.price)
        if b is not None:
            groups[(o.offset_s, b)].append(o)
    cells: list[Cell] = []
    for off in offsets:
        for b in range(len(EDGES) - 1):
            g = groups.get((off, b), [])
            if len(g) < min_n:
                continue
            gap, lo, hi, k = _bootstrap_gap(g, level, resamples, seed + off * 100 + b)
            mean_p = sum(o.price for o in g) / len(g)
            win = sum(o.y for o in g) / len(g)
            fee = taker_fee(mean_p)
            cells.append(Cell(off, bucket_label(b), len(g), k, mean_p, win, gap, lo, hi,
                              significant=(lo > 0 or hi < 0), side="YES" if gap > 0 else "NO",
                              fee=fee, after_fee=abs(gap) - fee))
    return cells


def summary(cells: list[Cell], level: float) -> dict:
    sig = [c for c in cells if c.significant]
    return {"cells": len(cells), "significant": len(sig),
            "expected_by_chance": round(len(cells) * (1 - level), 2),
            "significant_and_positive_after_fee": sum(1 for c in sig if c.after_fee > 0)}


def run(data_dir: Path, series: str = "KXBTC15M", level: float = 0.99, resamples: int = 5_000) -> dict:
    markets = load_markets_file(data_dir, series)
    trades = load_cache(data_dir, series)
    obs, notes = build_obs(markets, trades)
    cells = calibrate(obs, level=level, resamples=resamples)
    return {"series": series, "period": "research P: markets closing 2026-09-23 .. 2026-10-31 (UTC)",
            "level": level, "notes": notes, "summary": summary(cells, level),
            "cells": [asdict(c) for c in cells]}
