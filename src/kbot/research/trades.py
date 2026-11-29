"""Last trade before each H-001 checkpoint (read-only, public endpoints).

Verified 2026-11-29 against the live API: `GET /markets/trades` and `GET /historical/trades` take
`ticker`, `limit`, `min_ts`, `max_ts` in **seconds**, and return trades **newest first**; trades created
before `trades_created_ts` (GET /historical/cutoff) exist only in `/historical/trades`.
So `limit=1, min_ts=t-60, max_ts=t` is the last trade in the 60 s before checkpoint t.

Cache: data/kalshi/checkpoint_trades/<series>.jsonl, one line per (ticker, offset_s); resumable.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from kbot.research.holdout import assert_not_holdout

log = logging.getLogger(__name__)
OFFSETS_S = (600, 300, 120, 60, 30)
LOOKBACK_S = 60


def cache_path(data_dir: Path, series: str) -> Path:
    return data_dir / "kalshi" / "checkpoint_trades" / f"{series}.jsonl"


def load_cache(data_dir: Path, series: str) -> dict[tuple[str, int], dict]:
    p = cache_path(data_dir, series)
    out: dict[tuple[str, int], dict] = {}
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                out[(r["ticker"], r["offset_s"])] = r
    return out


def endpoint_for(checkpoint_s: int, trades_cutoff_s: int) -> str:
    return "/historical/trades" if checkpoint_s < trades_cutoff_s else "/markets/trades"


async def download(client, data_dir: Path, series: str, markets: list, trades_cutoff_s: int,
                   offsets=OFFSETS_S, _allow_holdout: bool = False) -> int:
    """markets: objects with .ticker and .close_ms. Never call with holdout markets (guarded)."""
    cache = load_cache(data_dir, series)
    p = cache_path(data_dir, series)
    p.parent.mkdir(parents=True, exist_ok=True)
    n_new = 0
    todo = [(m, o) for m in markets for o in offsets if (m.ticker, o) not in cache]
    with open(p, "a") as f:
        for i, (m, off) in enumerate(todo):
            if not _allow_holdout:
                assert_not_holdout(m.close_ms, "checkpoint trade")
            t = m.close_ms // 1000 - off
            body = await client.get(endpoint_for(t, trades_cutoff_s), auth=client.signer is not None,
                                    params={"ticker": m.ticker, "limit": 1, "min_ts": t - LOOKBACK_S, "max_ts": t})
            tr = (body.get("trades") or [None])[0]
            rec = {"ticker": m.ticker, "offset_s": off, "checkpoint_s": t,
                   "yes_price": tr.get("yes_price_dollars") if tr else None,
                   "created_time": tr.get("created_time") if tr else None}
            f.write(json.dumps(rec) + "\n")
            n_new += 1
            if i % 500 == 0:
                f.flush()
                log.info("checkpoint trades: %d/%d", i + 1, len(todo))
    return n_new
