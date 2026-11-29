"""On-disk cache of CF Benchmarks BRTI history (one gzip JSON file per UTC hour).

data/cf/BRTI/YYYY-MM-DD/HH.json.gz  ->  [{"time": ms, "value": "..."}, ...]   (5 Hz ticks)

Read-only: uses GET /cfbenchmarks/history/values via ReadOnlyClient (VERIFIED_FACTS 6.2).
An hour is cached only once it is complete (ends at least 2 minutes in the past).
"""
from __future__ import annotations

import gzip
import json
import logging
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger(__name__)
HOUR_MS = 3_600_000


def hour_floor(ms: int) -> int:
    return ms - ms % HOUR_MS


def hour_path(cache_dir: Path, hour_ms: int, index_id: str = "BRTI") -> Path:
    d = datetime.fromtimestamp(hour_ms / 1000, tz=UTC)
    return cache_dir / index_id / d.strftime("%Y-%m-%d") / f"{d.strftime('%H')}.json.gz"


def load_hour(cache_dir: Path, hour_ms: int) -> list[dict] | None:
    p = hour_path(cache_dir, hour_ms)
    if not p.exists():
        return None
    with gzip.open(p, "rt") as f:
        return json.load(f)


def save_hour(cache_dir: Path, hour_ms: int, rows: list[dict]) -> None:
    p = hour_path(cache_dir, hour_ms)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with gzip.open(tmp, "wt") as f:
        json.dump(rows, f)
    tmp.replace(p)


async def fetch_hours(client, hours: Iterable[int], cache_dir: Path, progress: bool = True) -> dict[int, list[dict]]:
    """Return rows for each hour, from cache or the API (caching complete hours)."""
    out: dict[int, list[dict]] = {}
    todo = sorted(set(hours))
    now_ms = int(time.time() * 1000)
    for i, h in enumerate(todo):
        rows = load_hour(cache_dir, h)
        if rows is None:
            rows = await client.cf_history_hour(h)
            if h + HOUR_MS + 120_000 < now_ms and rows:
                save_hour(cache_dir, h, rows)
            if progress and (i % 25 == 0 or i == len(todo) - 1):
                log.info("CF history: %d/%d hours (%s)", i + 1, len(todo),
                         datetime.fromtimestamp(h / 1000, tz=UTC).strftime("%Y-%m-%d %H:00Z"))
        out[h] = rows
    return out


def hours_for_markets(markets) -> list[int]:
    """Hours covering each market's opening and closing windows."""
    hs: set[int] = set()
    for m in markets:
        for t in (m.open_ms - 60_000, m.open_ms - 1000, m.close_ms - 60_000, m.close_ms - 1000):
            hs.add(hour_floor(t))
    return sorted(hs)
