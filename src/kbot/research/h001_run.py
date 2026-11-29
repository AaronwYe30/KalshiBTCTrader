"""Build H-001 rows for the RESEARCH period from cached CF history + checkpoint trades.
Holdout markets are excluded by holdout.research_split before anything is loaded."""
from __future__ import annotations

from collections import Counter, OrderedDict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from kbot.cfcache import hour_floor, load_hour
from kbot.market.registry import Market
from kbot.research.h001 import Row, features_at
from kbot.research.holdout import research_split
from kbot.research.labels import load_markets_file
from kbot.research.trades import OFFSETS_S, load_cache
from kbot.units import dec


class HourTicks:
    """Whole-second BRTI values from the CF cache, a few hours in memory at a time."""

    def __init__(self, cache_dir: Path, keep: int = 4):
        self.cache_dir = cache_dir
        self.keep = keep
        self._hours: OrderedDict[int, dict[int, Decimal]] = OrderedDict()
        self.missing_hours: set[int] = set()

    def _hour(self, h: int) -> dict[int, Decimal]:
        if h in self._hours:
            self._hours.move_to_end(h)
            return self._hours[h]
        rows = load_hour(self.cache_dir, h)
        d: dict[int, Decimal] = {}
        if rows is None:
            self.missing_hours.add(h)
        else:
            for r in rows:
                t = int(r["time"])
                if t % 1000 == 0:
                    d[t] = dec(r["value"])
        self._hours[h] = d
        if len(self._hours) > self.keep:
            self._hours.popitem(last=False)
        return d

    def __call__(self, ms: int) -> Decimal | None:
        return self._hour(hour_floor(ms)).get(ms)


def research_markets(data_dir: Path, series: str = "KXBTC15M") -> list[Market]:
    ms = [Market.from_api(m) for m in load_markets_file(data_dir, series)]
    ms = [m for m in ms if m.result in ("yes", "no") and m.floor_strike is not None]
    return sorted(research_split(ms, lambda m: m.close_ms), key=lambda m: m.close_ms)


def build_rows(data_dir: Path, series: str = "KXBTC15M", offsets=OFFSETS_S) -> tuple[list[Row], Counter]:
    markets = research_markets(data_dir, series)
    trades = load_cache(data_dir, series)
    ticks = HourTicks(data_dir / "cf")
    rows, notes = [], Counter()
    for m in markets:
        day = datetime.fromtimestamp(m.close_ms / 1000, tz=UTC).strftime("%Y-%m-%d")
        for off in offsets:
            probs, note = features_at(ticks, m.close_ms, off, m.floor_strike)
            tr = trades.get((m.ticker, off))
            pm = float(tr["yes_price"]) if tr and tr.get("yes_price") is not None else None
            if tr is None:
                notes["trade_not_downloaded"] += 1
            elif pm is None:
                notes["no_trade_in_60s"] += 1
            if note:
                notes[note] += 1
            rows.append(Row(m.ticker, day, off, 1 if m.result == "yes" else 0, pm, probs, note))
    notes["markets"] = len(markets)
    notes["missing_cf_hours"] = len(ticks.missing_hours)
    return rows, notes
