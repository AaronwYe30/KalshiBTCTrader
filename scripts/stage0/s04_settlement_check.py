"""Stage 0 / 04: test CF Benchmarks history access and try to reproduce recent settlements.

For up to N recently settled KXBTC15M markets:
  * fetch BRTI tick history via the Kalshi CF Benchmarks REST passthrough (needs an entitlement),
  * compute the 60 s average before close and before open under several boundary conventions,
  * compare with Kalshi's expiration_value and floor_strike (target), and the result.

Requires s02 to have run (uses data/stage0/s02_settled_markets.json). Read-only.
Run:  .venv/bin/python scripts/stage0/s04_settlement_check.py --n 8
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal

from common import OUT, get, report, save_json, signer_for

CONVENTIONS = {
    # name: (include start?, include end?, whole-second ticks only?) relative to window (T-60s, T)
    "(T-60,T] 1s": (False, True, True),
    "[T-60,T) 1s": (True, False, True),
    "[T-60,T] 1s": (True, True, True),
    "(T-60,T] all": (False, True, False),
    "[T-60,T) all": (True, False, False),
}


def to_ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def parse_ticks(body) -> list[tuple[int, Decimal]]:
    """Best-effort parse of CF Benchmarks value history: list of (time_ms, value)."""
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        body = body["data"]  # Kalshi passthrough wraps the CF response in {"data": ...}
    rows = body.get("payload", body) if isinstance(body, dict) else body
    if isinstance(rows, dict):
        rows = rows.get("values") or rows.get("data") or []
    ticks = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        t = r.get("time") or r.get("timestamp") or r.get("t")
        v = r.get("value") or r.get("v")
        if t is None or v is None:
            continue
        t = int(t)
        if t < 10**12:  # seconds -> ms
            t *= 1000
        ticks.append((t, Decimal(str(v))))
    return sorted(set(ticks))


def window_avg(ticks, end_ms: int, conv: str):
    inc_start, inc_end, whole_sec = CONVENTIONS[conv]
    start = end_ms - 60_000
    sel = [v for t, v in ticks
           if (not whole_sec or t % 1000 == 0)
           and (t > start or (inc_start and t == start)) and (t < end_ms or (inc_end and t == end_ms))]
    if not sel:
        return None, 0
    avg = sum(sel) / Decimal(len(sel))
    return avg.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), len(sel)


def iso_instant(ts_ms: int) -> str:
    # CF Benchmarks requires ISO_INSTANT, e.g. 2024-01-01T00:00:00.000Z (learned from s04 run 1).
    d = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def fetch_history(signer, ts_ms: int):
    r = get("prod", "/cfbenchmarks/history/values",
            params={"id": "BRTI", "timespan": "HOUR", "timestamp": iso_instant(ts_ms)}, signer=signer)
    return r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8)
    n = ap.parse_args().n
    settled = json.loads((OUT / "s02_settled_markets.json").read_text())
    settled = [m for m in settled if m.get("expiration_value") not in (None, "")][:n]
    if not settled:
        raise SystemExit("No settled markets with expiration_value in s02 output; run s02 first")
    signer = signer_for("prod")
    lines, rows = [], []

    probe = fetch_history(signer, to_ms(settled[0]["close_time"]))
    lines.append(f"CF passthrough http={probe.status_code}")
    save_json("s04_cf_probe.json", {"http": probe.status_code,
                                    "body_head": probe.text[:2000]})
    if probe.status_code != 200:
        lines.append("CF history not accessible (entitlement?). Settlement recomputation must use "
                     "live-captured cfbenchmarks_value ticks instead. See s04_cf_probe.json.")
        report("s04 settlement check", lines)
        return

    statuses, cache, first_error = [], {}, None

    def hour_ticks(hour_ms: int):
        # CF HOUR spans appear to need an hour-aligned timestamp (the only call that worked
        # started exactly on the hour); fetch each hour once and cache it.
        nonlocal first_error
        if hour_ms in cache:
            return cache[hour_ms]
        ticks_h = []
        for attempt in range(3):
            time.sleep(1.0 + attempt * 2)  # CF calls cost 50 tokens
            r = fetch_history(signer, hour_ms)
            statuses.append(r.status_code)
            if r.status_code == 200:
                ticks_h = parse_ticks(r.json())
                break
            if first_error is None:
                first_error = r.text[:500]
            if r.status_code == 400:
                break
        cache[hour_ms] = ticks_h
        print(f"  fetched hour {iso_instant(hour_ms)}: {len(ticks_h)} ticks (http {statuses[-1]})", flush=True)
        return ticks_h

    for m in settled:
        open_ms, close_ms = to_ms(m["open_time"]), to_ms(m["close_time"])
        hours = {(t // 3_600_000) * 3_600_000 for t in (open_ms - 60_000, open_ms, close_ms - 60_000, close_ms)}
        ticks = []
        for h in sorted(hours):
            ticks.extend(hour_ticks(h))
        ticks = sorted(set(ticks))
        row = {"ticker": m["ticker"], "kalshi_target": m.get("floor_strike"),
               "kalshi_expiration_value": m.get("expiration_value"), "result": m.get("result"),
               "n_ticks_fetched": len(ticks)}
        if len(ticks) > 2:
            spacing = sorted(b[0] - a[0] for a, b in zip(ticks, ticks[1:]))
            row["median_tick_spacing_ms"] = spacing[len(spacing) // 2]
        for conv in CONVENTIONS:
            row[f"close_avg {conv}"], row[f"close_n {conv}"] = window_avg(ticks, close_ms, conv)
            row[f"open_avg {conv}"], row[f"open_n {conv}"] = window_avg(ticks, open_ms, conv)
        rows.append(row)

    save_json("s04_settlement_rows.json", rows)
    lines.append(f"history call statuses: {statuses}")
    if first_error:
        lines.append(f"first history error body: {first_error}")
    if rows and rows[0]["n_ticks_fetched"] == 0:
        lines.append("History returned 200 but no ticks parsed - inspect s04_cf_probe.json for the format.")
    for conv in CONVENTIONS:
        ev_match = sum(1 for r in rows if r[f"close_avg {conv}"] is not None
                       and str(r[f"close_avg {conv}"]) == f"{Decimal(str(r['kalshi_expiration_value'])):.2f}")
        tgt_match = sum(1 for r in rows if r[f"open_avg {conv}"] is not None and r["kalshi_target"] is not None
                        and str(r[f"open_avg {conv}"]) == f"{Decimal(str(r['kalshi_target'])):.2f}")
        lines.append(f"{conv}: expiration_value matches {ev_match}/{len(rows)}, target matches {tgt_match}/{len(rows)}")
    if rows:
        lines.append(f"ticks per window / spacing example: {rows[0].get('close_n (T-60,T] 1s')} ticks, "
                     f"median spacing {rows[0].get('median_tick_spacing_ms')} ms")
    report("s04 settlement check", lines)


if __name__ == "__main__":
    main()
