"""Build H-002 rows (research period only) and run the registered selection."""
from __future__ import annotations

import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from kbot.models.model0 import p_yes
from kbot.research.h001 import Row, day_block_bootstrap, model_inputs
from kbot.research.h001_run import HourTicks, research_markets
from kbot.research.h002 import ZRow
from kbot.research.trades import OFFSETS_S, load_cache

WINDOW_MIN = 15                                  # fixed by H-001's selection (RESEARCH_LOG)
SPLIT_MS = int(datetime(2026, 10, 21, tzinfo=UTC).timestamp() * 1000)   # fit < split <= validate


def build_zrows(data_dir: Path, series: str = "KXBTC15M", markets: list | None = None) -> tuple[list[ZRow], Counter]:
    """Research markets by default. Only holdout_eval passes holdout markets explicitly."""
    if markets is None:
        markets = research_markets(data_dir, series)
    trades = load_cache(data_dir, series)
    ticks = HourTicks(data_dir / "cf")
    rows, notes = [], Counter()
    for m in markets:
        if m.expiration_value is None:
            notes["no_expiration_value"] += 1
            continue
        day = datetime.fromtimestamp(m.close_ms / 1000, tz=UTC).strftime("%Y-%m-%d")
        for off in OFFSETS_S:
            inp, note = model_inputs(ticks, m.close_ms, off, (WINDOW_MIN,))
            if inp is None:
                notes[note] += 1
                continue
            out = p_yes(inp.spot, m.floor_strike, off, inp.sigma[WINDOW_MIN],
                        published_sum=inp.published_sum, published=inp.published)
            thr = float(m.floor_strike) - 0.005
            x = (thr - out.mean) / out.sd if out.sd > 0 else math.copysign(math.inf, thr - out.mean)
            z = (float(m.expiration_value) - out.mean) / out.sd if out.sd > 0 else None
            tr = trades.get((m.ticker, off))
            pm = float(tr["yes_price"]) if tr and tr.get("yes_price") is not None else None
            rows.append(ZRow(m.ticker, day, m.close_ms, off, 1 if m.result == "yes" else 0, pm, out.p_yes, x, z))
    notes["markets"] = len(markets)
    return rows, notes


def split(rows: list[ZRow]) -> tuple[list[ZRow], list[ZRow]]:
    return [r for r in rows if r.close_ms < SPLIT_MS], [r for r in rows if r.close_ms >= SPLIT_MS]


def compare_with_market(f, rows: list[ZRow], resamples: int = 10_000, level: float = 0.995):
    """Day-block comparison of a fitted candidate vs the market on the given rows."""
    as_rows = [Row(r.ticker, r.day, r.offset_s, r.y, r.p_market, {0: f.p_yes(r)}) for r in rows]
    return [day_block_bootstrap(as_rows, 0, off, level=level, resamples=resamples) for off in OFFSETS_S]
