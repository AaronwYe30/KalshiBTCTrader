"""BRTI tick series and settlement windows (SETTLEMENT_SPEC §2, verified 2026-11-28).

Settlement value for a market closing at T = mean of the 60 BRTI values stamped on whole
seconds T-60s, T-59s, ..., T-1s (window [T-60s, T)), rounded half-up to 2 decimals.

Sources, in priority order for a given whole second:
  1. `cfbenchmarks_value` (1 Hz) — the settlement series
  2. `cfbenchmarks_value_5hz` at a whole-second stamp — identical where both exist (verified)
  3. CF Benchmarks REST history (5 Hz; whole-second stamps)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal

from kbot.units import dec, round2

WINDOW_MS = 60_000
SETTLEMENT_RULE = "KXBTC15M: mean of 60 whole-second BRTI values in [T-60s, T), round half-up to 2dp (v1, 2026-11-28)"


@dataclass
class Window:
    close_ms: int
    values: list[Decimal]
    missing_ms: list[int]
    sources: dict[str, int]

    @property
    def complete(self) -> bool:
        return not self.missing_ms and len(self.values) == 60

    @property
    def value(self) -> Decimal | None:
        """Official-style settlement value, only when all 60 seconds are present."""
        return round2(sum(self.values) / Decimal(60)) if self.complete else None

    @property
    def n(self) -> int:
        return len(self.values)


@dataclass
class BrtiSeries:
    ticks: dict[int, Decimal] = field(default_factory=dict)   # whole-second ms -> value
    source: dict[int, str] = field(default_factory=dict)
    conflicts: list[tuple[int, str, str]] = field(default_factory=list)
    _rank = {"1hz": 0, "5hz": 1, "cf_history": 2}

    def add(self, t_ms: int, value: str | Decimal, src: str) -> None:
        if t_ms % 1000:
            return  # only whole-second values belong to the settlement series
        v = dec(value)
        old = self.ticks.get(t_ms)
        if old is not None:
            if old != v:
                self.conflicts.append((t_ms, f"{self.source[t_ms]}={old}", f"{src}={v}"))
            if self._rank[src] >= self._rank[self.source[t_ms]]:
                return
        self.ticks[t_ms] = v
        self.source[t_ms] = src

    def add_message(self, m: dict) -> bool:
        """Add a raw `cfbenchmarks_value` / `cfbenchmarks_value_5hz` WebSocket message."""
        t = m.get("type")
        if t not in ("cfbenchmarks_value", "cfbenchmarks_value_5hz"):
            return False
        body = m.get("msg") or {}
        if body.get("index_id", "BRTI") != "BRTI":
            return False
        try:
            d = json.loads(body["data"])
            self.add(int(d["time"]), d["value"], "1hz" if t == "cfbenchmarks_value" else "5hz")
            return True
        except (KeyError, ValueError, TypeError):
            return False

    def add_cf_history(self, rows: list[dict]) -> None:
        for r in rows:
            try:
                self.add(int(r["time"]), r["value"], "cf_history")
            except (KeyError, ValueError, TypeError):
                continue

    def window(self, close_ms: int) -> Window:
        if close_ms % 1000:
            raise ValueError("close_ms must be on a whole second")
        values, missing, sources = [], [], {}
        for t in range(close_ms - WINDOW_MS, close_ms, 1000):
            v = self.ticks.get(t)
            if v is None:
                missing.append(t)
            else:
                values.append(v)
                sources[self.source[t]] = sources.get(self.source[t], 0) + 1
        return Window(close_ms, values, missing, sources)

    def partial(self, close_ms: int, now_ms: int) -> tuple[Decimal, int, int]:
        """During the final minute: (sum of published window values, count published, count remaining)."""
        start = close_ms - WINDOW_MS
        known = [self.ticks[t] for t in range(start, min(now_ms + 1, close_ms), 1000)
                 if t % 1000 == 0 and t in self.ticks and t <= now_ms]
        total = sum(known, Decimal(0))
        published = len(known)
        return total, published, 60 - published

    def covered(self, start_ms: int, end_ms: int) -> float:
        """Fraction of whole seconds in [start, end) that we have."""
        secs = range(start_ms - start_ms % 1000 + (1000 if start_ms % 1000 else 0), end_ms, 1000)
        n = len(secs)
        return (sum(1 for t in secs if t in self.ticks) / n) if n else 0.0
