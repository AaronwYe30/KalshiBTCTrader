"""Overnight 2026-12-02 (exploratory, research only). Look for less efficient Kalshi markets with public, read-only data.

  .venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py sister     [--smoke] [--rate 50]
  .venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py categories [--smoke] [--rate 50]
  .venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py weather    [--smoke] [--rate 50]

Read-only GETs only (kbot ReadOnlyClient, no key needed). Endpoints verified in docs.kalshi.com on 2026-12-02:
  GET /series, GET /series/{s}; GET /markets (series_ticker, status=settled, min/max_settled_ts, cursor, limit<=1000);
  GET /historical/markets (series_ticker, cursor); GET /series/{s}/markets/{t}/candlesticks and
  GET /historical/markets/{t}/candlesticks (start_ts, end_ts, period_interval in {1, 60, 1440}); GET /markets/trades.
Weather forecasts: Open-Meteo Previous Runs API (https://previous-runs-api.open-meteo.com/v1/forecast), hourly
  temperature_2m_previous_day1 (the forecast made one day earlier), so the forecast is known before the decision time.
Never touches KXBTC15M holdout periods (KXBTC15M is not scanned). Analysis windows are fixed below; later data is left
untouched so a promising idea can be tested once on it later.
Caches in data/derived/scan/ so runs resume. Prices are the candle CLOSE of the YES bid/ask at or before each checkpoint.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import os
import random
import sys
from collections import defaultdict

UTC = dt.timezone.utc
TS = lambda y, m, d: int(dt.datetime(y, m, d, tzinfo=UTC).timestamp())
SISTER = ["KXETH15M", "KXSOL15M", "KXXRP15M", "KXDOGE15M", "KXHYPE15M", "KXBNB15M"]
SISTER_WINDOW = (TS(2026, 10, 1), TS(2026, 11, 1))            # settled in October 2026
CAT_WINDOW = (TS(2026, 10, 1), TS(2026, 11, 16))              # settled Oct 1 - Nov 15 2026
WEATHER_WINDOW = (TS(2026, 10, 1), TS(2026, 11, 16))
# Approximate coordinates for daily-high series (forecast point). Settlement uses Kalshi's named source; a fitted bias
# absorbs the gap between this point and the settlement station. Extend if the scan prints unmatched series.
CITY = {"NY": (40.7789, -73.9692, "America/New_York"), "CHI": (41.7868, -87.7522, "America/Chicago"),
        "MIA": (25.7959, -80.2870, "America/New_York"), "LAX": (33.9425, -118.4081, "America/Los_Angeles"),
        "AUS": (30.1945, -97.6699, "America/Chicago"), "DEN": (39.8561, -104.6737, "America/Denver"),
        "PHIL": (39.8719, -75.2411, "America/New_York"), "PHX": (33.4342, -112.0116, "America/Phoenix"),
        "SEA": (47.4502, -122.3088, "America/Los_Angeles"), "SFO": (37.6213, -122.3790, "America/Los_Angeles"),
        "DAL": (32.8471, -96.8518, "America/Chicago"), "BOS": (42.3656, -71.0096, "America/New_York"),
        "HOU": (29.6454, -95.2789, "America/Chicago"), "ATL": (33.6407, -84.4277, "America/New_York"),
        "LV": (36.0840, -115.1537, "America/Los_Angeles"), "MIN": (44.8848, -93.2223, "America/Chicago"),
        "DC": (38.8512, -77.0402, "America/New_York")}


def money(x):
    """Price from a candle field: '0.5600' dollars, or an OHLC dict with close_dollars/close (cents if > 1)."""
    if x is None:
        return None
    if isinstance(x, dict):
        for k in ("close_dollars", "close"):
            if x.get(k) is not None:
                return money(x[k])
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v / 100 if v > 1.0 else v


def fee(p, mult=1.0):
    return 0.07 * mult * p * (1 - p)


class Cache:
    def __init__(self, root, name):
        os.makedirs(root, exist_ok=True)
        self.path = os.path.join(root, name + ".jsonl"); self.d = {}
        if os.path.exists(self.path):
            for ln in open(self.path):
                if ln.strip():
                    r = json.loads(ln); self.d[r["k"]] = r["v"]
        self.f = open(self.path, "a")

    def get(self, k):
        return self.d.get(k)

    def put(self, k, v):
        self.d[k] = v; self.f.write(json.dumps({"k": k, "v": v}) + "\n"); self.f.flush()


async def settled_markets(c, cache, series, window, cap=None):
    key = f"markets|{series}|{window[0]}|{window[1]}"
    if cache.get(key) is not None:
        return cache.get(key)
    out, seen = [], set()
    cursor = None
    while True:                                   # live tier
        p = {"series_ticker": series, "status": "settled", "min_settled_ts": window[0], "max_settled_ts": window[1], "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        try:
            body = await c.get("/markets", params=p)
        except Exception as e:  # noqa: BLE001
            print(f"  /markets failed for {series}: {e}"); break
        for m in body.get("markets", []):
            if m.get("ticker") not in seen:
                seen.add(m["ticker"]); out.append(m)
        cursor = body.get("cursor")
        if not cursor:
            break
    cursor, pages = None, 0
    while pages < 50:                             # historical tier (no time filter: filter client-side)
        p = {"series_ticker": series, "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        try:
            body = await c.get("/historical/markets", params=p)
        except Exception:  # noqa: BLE001
            break
        for m in body.get("markets", []):
            ct = m.get("close_time")
            if not ct or m.get("ticker") in seen:
                continue
            t = int(dt.datetime.fromisoformat(ct.replace("Z", "+00:00")).timestamp())
            if window[0] <= t < window[1] + 86400:
                seen.add(m["ticker"]); out.append(m)
        cursor = body.get("cursor"); pages += 1
        if not cursor:
            break
    keep = [m for m in out if m.get("result") in ("yes", "no")]
    keep.sort(key=lambda m: m.get("close_time", ""))
    if cap and len(keep) > cap:
        random.Random(series).shuffle(keep); keep = sorted(keep[:cap], key=lambda m: m.get("close_time", ""))
    slim = [{k: m.get(k) for k in ("ticker", "event_ticker", "close_time", "result", "strike_type", "floor_strike",
                                    "cap_strike", "expiration_value", "volume_fp", "rules_primary")} for m in keep]
    cache.put(key, slim)
    return slim


async def candles(c, cache, series, ticker, start, end, interval):
    key = f"candles|{ticker}|{start}|{end}|{interval}"
    v = cache.get(key)
    if v is not None:
        return v
    params = {"start_ts": start, "end_ts": end, "period_interval": interval}
    body = None
    for path in (f"/series/{series}/markets/{ticker}/candlesticks", f"/historical/markets/{ticker}/candlesticks"):
        try:
            body = await c.get(path, params=params); break
        except Exception:  # noqa: BLE001
            continue
    rows = []
    for k in (body or {}).get("candlesticks", []) or []:
        rows.append([k.get("end_period_ts"), money(k.get("yes_bid")), money(k.get("yes_ask")),
                     money(k.get("price")), k.get("volume_fp") or k.get("volume")])
    cache.put(key, rows)
    return rows


def quote_at(rows, t):
    """YES bid/ask from the last candle ending at or before t (both sides must be present and sensible)."""
    best = None
    for r in rows:
        if r[0] is not None and r[0] <= t:
            best = r
    if not best or best[1] is None or best[2] is None:
        return None
    b, a = best[1], best[2]
    if not (0 < a <= 1 and 0 <= b < 1 and a > b):
        return None
    return b, a


def close_ts(m):
    return int(dt.datetime.fromisoformat(m["close_time"].replace("Z", "+00:00")).timestamp())


def boot_t(vals, groups, n=1000, seed=1):
    """Mean, cluster-bootstrap SE (clusters = groups) and t."""
    if len(vals) < 5:
        return float("nan"), float("nan"), float("nan")
    by = defaultdict(list)
    for v, g in zip(vals, groups):
        by[g].append(v)
    keys = list(by); rng = random.Random(seed); ms = []
    for _ in range(n):
        s = c = 0
        for _k in keys:
            g = by[keys[rng.randrange(len(keys))]]; s += sum(g); c += len(g)
        ms.append(s / c)
    mu = sum(vals) / len(vals); se = (sum((x - sum(ms) / n) ** 2 for x in ms) / (n - 1)) ** 0.5
    return mu, se, (mu / se if se > 0 else float("nan"))


BUCKETS = [(0.02, 0.10), (0.10, 0.25), (0.25, 0.45), (0.45, 0.55), (0.55, 0.75), (0.75, 0.90), (0.90, 0.98)]


def taker_table(obs, label, lines, cells):
    """obs: list of (group, price_paid, win, fee_mult). Buy-at-ask P&L by price bucket."""
    lines.append(f"  {label}")
    for lo, hi in BUCKETS:
        sel = [o for o in obs if lo <= o[1] < hi]
        if len(sel) < 30:
            continue
        pnl = [o[2] - o[1] - fee(o[1], o[3]) for o in sel]
        mu, se, t = boot_t(pnl, [o[0] for o in sel])
        won = sum(o[2] for o in sel) / len(sel); paid = sum(o[1] for o in sel) / len(sel)
        lines.append(f"    price {lo:.2f}-{hi:.2f}  n {len(sel):>5}  paid {paid:.3f}  won {won:.3f}  net {100*mu:+6.2f}c  (SE {100*se:4.2f}, t {t:+.2f})")
        cells.append((t, f"{label} {lo:.2f}-{hi:.2f}", len(sel), mu))


def report_cells(cells, lines):
    cells = [c for c in cells if c[0] == c[0]]
    lines.append(f"\n  cells tested: {len(cells)}; |t| > 2.58 expected by chance ~{0.01*len(cells):.1f}; found {sum(1 for c in cells if abs(c[0]) > 2.58)}")
    for t, name, n, mu in sorted(cells, key=lambda c: -c[0])[:8]:
        lines.append(f"    best: {name:<55} n {n:>5}  net {100*mu:+6.2f}c  t {t:+.2f}")


# ----------------------------------------------------------------------------------------------------- modes
async def sister(c, cache, a, lines):
    cps = (600, 300, 120, 60)
    cells = []
    for s in (SISTER[:2] if a.smoke else SISTER):
        try:
            info = (await c.get(f"/series/{s}")).get("series", {})
        except Exception as e:  # noqa: BLE001
            lines.append(f"\n{s}: not found ({str(e)[:60]})"); continue
        mult = float(info.get("fee_multiplier") or 1)
        ms = await settled_markets(c, cache, s, SISTER_WINDOW, cap=40 if a.smoke else 1000)
        obs = {cp: {"yes": [], "no": []} for cp in cps}; spreads = defaultdict(list); vols = []
        for m in ms:
            T = close_ts(m); rows = await candles(c, cache, s, m["ticker"], T - 960, T, 1)
            y = 1 if m["result"] == "yes" else 0; day = T // 86400
            try:
                vols.append(float(m.get("volume_fp") or 0))
            except ValueError:
                pass
            for cp in cps:
                q = quote_at(rows, T - cp)
                if not q:
                    continue
                b, ask = q; spreads[cp].append(ask - b)
                obs[cp]["yes"].append((day, ask, y, mult)); obs[cp]["no"].append((day, 1 - b, 1 - y, mult))
        vs = sorted(vols)
        lines.append(f"\n{s}: {len(ms)} settled markets sampled (Oct 2026), fee {info.get('fee_type')} x{mult}, "
                     f"median volume {vs[len(vs)//2] if vs else 0:,.0f} contracts")
        for cp in cps:
            sp = sorted(spreads[cp])
            if sp:
                lines.append(f"  {cp}s before close: median spread {100*sp[len(sp)//2]:.1f}c (quotes {len(sp)})")
            taker_table(obs[cp]["yes"], f"{s} {cp}s buy YES at ask", lines, cells)
            taker_table(obs[cp]["no"], f"{s} {cp}s buy NO at ask", lines, cells)
        if a.trades and ms:
            await who_earns(c, cache, s, ms[: (20 if a.smoke else 300)], mult, lines)
    report_cells(cells, lines)


async def who_earns(c, cache, s, ms, mult, lines):
    """Realized P&L of every trade held to settlement: taker vs maker (maker fee 0)."""
    tg = tc = tf = 0.0
    for m in ms:
        key = f"trades|{m['ticker']}"; tr = cache.get(key)
        if tr is None:
            tr, cursor, pages = [], None, 0
            while pages < 20:
                p = {"ticker": m["ticker"], "limit": 1000}
                if cursor:
                    p["cursor"] = cursor
                try:
                    body = await c.get("/markets/trades", params=p)
                except Exception:  # noqa: BLE001
                    break
                for t in body.get("trades", []):
                    side = t.get("taker_outcome_side") or t.get("taker_side")
                    tr.append([float(t.get("yes_price_dollars") or 0), float(t.get("count_fp") or 0), side])
                cursor = body.get("cursor"); pages += 1
                if not cursor:
                    break
            cache.put(key, tr)
        y = 1 if m["result"] == "yes" else 0
        for yp, cnt, side in tr:
            if side not in ("yes", "no") or not 0 < yp < 1:
                continue
            paid = yp if side == "yes" else 1 - yp; win = y if side == "yes" else 1 - y
            tg += cnt * (win - paid); tf += cnt * fee(paid, mult); tc += cnt
    if tc:
        lines.append(f"  who earns ({len(ms)} markets, {tc:,.0f} contracts): taker gross {100*tg/tc:+.2f}c, fee {100*tf/tc:.2f}c, "
                     f"taker net {100*(tg-tf)/tc:+.2f}c, maker {100*-tg/tc:+.2f}c per contract (no CI; markets correlated within a day)")


async def categories(c, cache, a, lines):
    body = await c.get("/series", params={"include_volume": "true"})
    series = body.get("series", [])
    bycat = defaultdict(list)
    for s in series:
        t = s.get("ticker", "")
        if not t or t.startswith("KXBTC15M"):
            continue
        try:
            v = float(s.get("volume_fp") or 0)
        except ValueError:
            v = 0
        bycat[s.get("category") or "?"].append((v, t, s))
    lines.append(f"series listed: {len(series)}; categories: {', '.join(f'{k} ({len(v)})' for k, v in sorted(bycat.items()))}")
    cps = ((86400, "24h"), (6 * 3600, "6h"), (3600, "1h"))
    cells = []
    nser = 2 if a.smoke else a.series_per_category
    for cat, lst in sorted(bycat.items()):
        lst.sort(reverse=True)
        obs = {lab: {"yes": [], "no": []} for _, lab in cps}; spreads = defaultdict(list); nm = 0; used = []
        for v, t, s in lst[:nser]:
            mult = float(s.get("fee_multiplier") or 1)
            ms = await settled_markets(c, cache, t, CAT_WINDOW, cap=15 if a.smoke else a.markets_per_series)
            used.append(f"{t}({len(ms)})")
            for m in ms:
                T = close_ts(m); rows = await candles(c, cache, t, m["ticker"], T - 2 * 86400, T, 60)
                y = 1 if m["result"] == "yes" else 0; g = m.get("event_ticker") or m["ticker"]; nm += 1
                for off, lab in cps:
                    q = quote_at(rows, T - off)
                    if not q:
                        continue
                    b, ask = q; spreads[lab].append(ask - b)
                    obs[lab]["yes"].append((g, ask, y, mult)); obs[lab]["no"].append((g, 1 - b, 1 - y, mult))
        lines.append(f"\n== {cat}: {nm} markets from {', '.join(used)}")
        for _, lab in cps:
            sp = sorted(spreads[lab])
            if sp:
                lines.append(f"  {lab} before close: median spread {100*sp[len(sp)//2]:.1f}c over {len(sp)} quotes")
            taker_table(obs[lab]["yes"], f"{cat} {lab} buy YES at ask", lines, cells)
            taker_table(obs[lab]["no"], f"{cat} {lab} buy NO at ask", lines, cells)
    report_cells(cells, lines)


async def open_meteo(lat, lon, tz, start_date, end_date):
    import httpx
    url = "https://previous-runs-api.open-meteo.com/v1/forecast"
    p = {"latitude": lat, "longitude": lon, "hourly": "temperature_2m_previous_day1", "temperature_unit": "fahrenheit",
         "timezone": tz, "start_date": start_date, "end_date": end_date}
    async with httpx.AsyncClient(timeout=60) as h:
        r = await h.get(url, params=p)
        r.raise_for_status()
        return r.json()


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bracket_prob(m, mean, sd):
    st, f, cp = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if st == "between" and f is not None and cp is not None:
        return norm_cdf((cp + 0.5 - mean) / sd) - norm_cdf((f - 0.5 - mean) / sd)
    if st == "greater" and f is not None:
        return 1 - norm_cdf((f + 0.5 - mean) / sd)
    if st == "less" and cp is not None:
        return norm_cdf((cp - 0.5 - mean) / sd)
    return None


def bracket_wins(m, temp):
    st, f, cp = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if st == "between" and f is not None and cp is not None:
        return f <= temp <= cp
    if st == "greater" and f is not None:
        return temp > f
    if st == "less" and cp is not None:
        return temp < cp
    return None


async def weather(c, cache, a, lines):
    body = await c.get("/series", params={"include_volume": "true"})
    highs = [s for s in body.get("series", []) if s.get("ticker", "").startswith("KXHIGH")]
    matched, unmatched = [], []
    for s in highs:
        city = s["ticker"][len("KXHIGH"):]
        (matched if city in CITY else unmatched).append((float(s.get("volume_fp") or 0), s["ticker"], city, s))
    matched.sort(reverse=True)
    lines.append(f"daily-high series: {len(highs)}; with coordinates: {[m[1] for m in matched]}; unmatched: {[u[1] for u in unmatched]}")
    allrows = []
    for _, t, city, s in matched[: (2 if a.smoke else 8)]:
        lines.append(f"\n{t}: settlement sources {[x.get('name') for x in s.get('settlement_sources') or []]}")
        ms = await settled_markets(c, cache, t, WEATHER_WINDOW, cap=60 if a.smoke else None)
        if not ms:
            continue
        lat, lon, tz = CITY[city]
        days = sorted({m["event_ticker"] for m in ms if m.get("event_ticker")})
        start = dt.datetime.fromtimestamp(WEATHER_WINDOW[0], UTC).date().isoformat()
        end = dt.datetime.fromtimestamp(WEATHER_WINDOW[1], UTC).date().isoformat()
        key = f"openmeteo|{t}|{start}|{end}"
        fc = cache.get(key)
        if fc is None:
            try:
                fc = await open_meteo(lat, lon, tz, start, end); cache.put(key, fc)
            except Exception as e:  # noqa: BLE001
                lines.append(f"  Open-Meteo failed: {e}"); continue
        hours = fc.get("hourly", {}); times = hours.get("time", []); vals = hours.get("temperature_2m_previous_day1", [])
        fmax = defaultdict(lambda: -1e9)
        for tm, v in zip(times, vals):
            if v is not None:
                fmax[tm[:10]] = max(fmax[tm[:10]], v)
        # target date of each event: the local date of the market close minus a few hours (close is after the day ends)
        by_event = defaultdict(list)
        for m in ms:
            by_event[m["event_ticker"]].append(m)
        n_sem = n_sem_ok = 0
        # Which local date does an event cover? Try two readings of the close time on the first 60% of events and keep
        # the one whose forecast error is smaller (alignment only; reported below).
        evs = sorted(by_event.items(), key=lambda kv: max(close_ts(m) for m in kv[1]))
        def ev_date(mk, back_h):
            T = max(close_ts(m) for m in mk)
            return (dt.datetime.fromtimestamp(T, UTC) - dt.timedelta(hours=5 + back_h)).date().isoformat()
        def ev_actual(mk):
            for m in mk:
                try:
                    return float(m.get("expiration_value"))
                except (TypeError, ValueError):
                    continue
            return None
        best_back, best_err = 8, None
        for back_h in (8, 32):
            errs = [abs(ev_actual(mk) - fmax[ev_date(mk, back_h)]) for _, mk in evs[: int(len(evs) * 0.6)]
                    if ev_actual(mk) is not None and fmax.get(ev_date(mk, back_h), -1e9) > -1e8]
            if errs and (best_err is None or sum(errs) / len(errs) < best_err):
                best_back, best_err = back_h, sum(errs) / len(errs)
        lines.append(f"  date alignment: close time minus {best_back} h (mean |actual - forecast| on early events {best_err if best_err is None else round(best_err, 2)}F)")
        for ev, mk in by_event.items():
            date = ev_date(mk, best_back)
            f = fmax.get(date)
            if f is None or f < -1e8:
                continue
            actual = ev_actual(mk)
            if actual is not None:                # check our reading of the bracket rules against Kalshi's results
                for m in mk:
                    w = bracket_wins(m, round(actual))
                    if w is not None:
                        n_sem += 1; n_sem_ok += int(w == (m["result"] == "yes"))
            # decision time: 09:00 ET (UTC-5) on the target date (forecast made >= 1 day earlier is known by then)
            dec = int(dt.datetime.fromisoformat(date + "T09:00:00").replace(tzinfo=dt.timezone(dt.timedelta(hours=-5))).timestamp())
            for m in mk:
                rows = await candles(c, cache, t, m["ticker"], dec - 6 * 3600, dec, 60)
                q = quote_at(rows, dec)
                allrows.append(dict(series=t, event=ev, date=date, fc=f, actual=actual, m=m, q=q, y=1 if m["result"] == "yes" else 0))
        lines.append(f"  events {len(by_event)}; bracket-rule check vs Kalshi results: {n_sem_ok}/{n_sem} agree")
    # fit bias and spread of (actual - forecast) per series on the first 60% of dates, test on the rest
    lines.append("\nforecast model: actual daily high ~ Normal(forecast + bias, sd), fitted per series on the first 60% of dates")
    trades = []; ll = defaultdict(list)
    for t in sorted({r["series"] for r in allrows}):
        rs = [r for r in allrows if r["series"] == t]
        dates = sorted({r["date"] for r in rs}); cut = dates[int(len(dates) * 0.6)] if dates else None
        ev_err = {}
        for r in rs:
            if r["actual"] is not None and r["date"] < cut:
                ev_err[r["event"]] = r["actual"] - r["fc"]
        errs = list(ev_err.values())
        if len(errs) < 8:
            lines.append(f"  {t}: too few training days ({len(errs)})"); continue
        bias = sum(errs) / len(errs); sd = max(1.5, (sum((e - bias) ** 2 for e in errs) / (len(errs) - 1)) ** 0.5)
        lines.append(f"  {t}: train days {len(errs)}, bias {bias:+.2f}F, sd {sd:.2f}F")
        for r in rs:
            if r["date"] < cut or r["q"] is None:
                continue
            p = bracket_prob(r["m"], r["fc"] + bias, sd)
            if p is None:
                continue
            b, ask = r["q"]; mid = (b + ask) / 2; y = r["y"]
            pc = min(max(p, 0.005), 0.995); mc = min(max(mid, 0.005), 0.995)
            ll["model"].append(-(y * math.log(pc) + (1 - y) * math.log(1 - pc))); ll["market"].append(-(y * math.log(mc) + (1 - y) * math.log(1 - mc)))
            if p - ask - fee(ask) >= a.theta:
                trades.append((r["date"], ask, y, p))
            elif (1 - p) - (1 - b) - fee(1 - b) >= a.theta:
                trades.append((r["date"], 1 - b, 1 - y, 1 - p))
    if ll["model"]:
        lm = sum(ll["model"]) / len(ll["model"]); lk = sum(ll["market"]) / len(ll["market"])
        lines.append(f"\n  TEST dates, log loss: model {lm:.4f} vs market mid {lk:.4f} over {len(ll['model'])} brackets ({'model better' if lm < lk else 'market better'})")
    if trades:
        pnl = [y - px - fee(px) for _, px, y, _ in trades]
        mu, se, tt = boot_t(pnl, [d for d, *_ in trades])
        lines.append(f"  TEST dates, buy when model - ask - fee >= {100*a.theta:.0f}c: {len(trades)} trades, won {sum(t[2] for t in trades)/len(trades):.2f}, "
                     f"avg price {sum(t[1] for t in trades)/len(trades):.2f}, model said {sum(t[3] for t in trades)/len(trades):.2f}, net {100*mu:+.2f}c (SE {100*se:.2f}, t {tt:+.2f}; clustered by date)")
    else:
        lines.append("  no test trades")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["sister", "categories", "weather"])
    ap.add_argument("--smoke", action="store_true", help="tiny run to check everything works (about 1-2 minutes)")
    ap.add_argument("--rate", type=float, default=50, help="read tokens/s (10 per request); keep low, the recorder shares the limit")
    ap.add_argument("--trades", action="store_true", help="sister: also download trades for the who-earns check (slower)")
    ap.add_argument("--series-per-category", type=int, default=8)
    ap.add_argument("--markets-per-series", type=int, default=150)
    ap.add_argument("--theta", type=float, default=0.05)
    ap.add_argument("--data", default="data")
    a = ap.parse_args()
    sys.path.insert(0, "src")
    from kbot.kalshi.rest import ReadOnlyClient
    c = ReadOnlyClient("prod", None, tokens_per_s=a.rate)
    cache = Cache(os.path.join(a.data, "derived", "scan"), a.mode + ("_smoke" if a.smoke else ""))
    lines = [f"kalshi_scan {a.mode} {'(SMOKE)' if a.smoke else ''} run {dt.datetime.now(UTC).isoformat()[:19]}Z"]
    try:
        await {"sister": sister, "categories": categories, "weather": weather}[a.mode](c, cache, a, lines)
    finally:
        await c.aclose()
    out = os.path.join(a.data, "derived", "scan", f"{a.mode}{'_smoke' if a.smoke else ''}_report.txt")
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines)); print(f"\nreport: {out}")


if __name__ == "__main__":
    asyncio.run(main())
