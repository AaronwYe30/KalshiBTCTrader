"""Stage 3 groundwork: a settled-market label set built from Kalshi markets + CF history.

For every settled KXBTC15M market: target K, official expiration value, result, and our own
expiration value recomputed from CF BRTI history with the verified rule. A label is usable
only if our recomputation matches Kalshi exactly (status "match"). This doubles as a
large-scale settlement-rule check (thousands of markets, not just the ones we recorded).
"""
from __future__ import annotations

import json
from pathlib import Path

from kbot.market.registry import Registry, check_market
from kbot.state.brti import BrtiSeries

MARKETS_FILE = "kalshi/markets/{series}.jsonl"
LABELS_FILE = "derived/labels/{series}.jsonl"


def load_markets_file(data_dir: Path, series: str) -> list[dict]:
    p = data_dir / MARKETS_FILE.format(series=series)
    if not p.exists():
        return []
    out: dict[str, dict] = {}
    for line in p.read_text().splitlines():
        if line.strip():
            m = json.loads(line)
            out[m["ticker"]] = m
    return list(out.values())


def save_markets_file(data_dir: Path, series: str, markets: list[dict]) -> Path:
    existing = {m["ticker"]: m for m in load_markets_file(data_dir, series)}
    for m in markets:
        existing[m["ticker"]] = m
    p = data_dir / MARKETS_FILE.format(series=series)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(m) + "\n" for m in sorted(existing.values(), key=lambda x: x["close_time"])))
    tmp.replace(p)
    return p


def build_labels(markets: list[dict], brti: BrtiSeries) -> list[dict]:
    reg = Registry()
    for m in markets:
        if m.get("open_time") and m.get("close_time"):
            reg.upsert(m)
    rows = []
    for mk in reg.by_close():
        if mk.expiration_value is None:
            continue
        c = check_market(mk, reg, brti)
        rows.append({
            "ticker": mk.ticker, "open_ms": mk.open_ms, "close_ms": mk.close_ms,
            "target": str(mk.floor_strike) if mk.floor_strike is not None else None,
            "official_value": str(mk.expiration_value), "computed_value": str(c.computed) if c.computed else None,
            "result": mk.result, "status": c.status, "target_chain": c.target_status, "target_local": c.target_local,
            "missing_seconds": c.missing_seconds, "usable": c.status == "match" and c.target_status != "chain_mismatch",
        })
    return rows


def save_labels(data_dir: Path, series: str, rows: list[dict]) -> Path:
    p = data_dir / LABELS_FILE.format(series=series)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return p
