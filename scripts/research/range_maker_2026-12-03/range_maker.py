"""Range long shots: did the people who SOLD them make money? (2026-12-03, exploratory, read-only, research only)

ladder_scan (2026-12-02) found that on Kalshi's hourly BTC range markets (KXBTC) the YES ask of 5-10c contracts is far
above their win rate (paid ~7.5c, won ~1.4-2.6%: -5 to -7c per contract for a buyer, in Sep-Oct and in November), while
buying the NO side loses a little too: the spread is wide. A buyer cannot use that; someone who POSTS the sell orders
(a maker) might. Candles show quotes, not fills. Kalshi's trade prints say which side the taker was on, so this script
measures what makers actually earned on long-shot range contracts, held to settlement:
  A  maker SOLD the long shot   (taker bought YES at p):    maker P&L = p - result
  B  maker BOUGHT the long shot (taker bought NO at 1 - p): maker P&L = result - p
per contract, with maker fee 0 and with the 0.0175 x P x (1-P) maker fee (100-lot rounding), by trade price, period
(Sep 23-Oct 31 find, Nov 1-28 confirm; D-039) and minutes before close, contract-weighted, day-clustered bootstrap SE;
plus the size of the whole pie: contracts and maker dollars per day across ALL makers (scaled for the sampling).
Markets: KXBTC ranges whose YES ask was 2-20c at 30 or 15 min before close (read from the ladder cache), volume > 0,
every Nth hourly event (--events-step), at most --max-per-event per event. Trades in the last 60 min before close.
This is an upper bound for us: a new maker joins the back of the queue and may be filled mostly on the trades that
go against it. It measures what the makers who were filled earned, not what we would earn.

  .venv/bin/python scripts/research/range_maker_2026-12-03/range_maker.py --smoke   # 6 events + diagnostics, ~6 min (mostly the volume listing, reused later)
  .venv/bin/python scripts/research/range_maker_2026-12-03/range_maker.py           # ~1 h at --rate 10
  python3 scripts/research/range_maker_2026-12-03/range_maker.py --selftest         # offline logic check

Needs data/derived/ladder/ladder.jsonl from ladder_scan.py (already downloaded on 2026-12-03). Read-only GETs (kbot
ReadOnlyClient, no key): GET /series/{s}; GET /markets (series_ticker, status=settled, min/max_settled_ts, cursor, limit)
for each market's volume; GET /markets/trades (ticker, min_ts, max_ts, limit, cursor), falling back to
GET /historical/trades when the live tier returns nothing. Never touches KXBTC15M. Caches in data/derived/range_maker/.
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overnight_2026-12-02"))
sys.path.insert(0, os.path.join(HERE, "..", "ladder_2026-12-02"))
from kalshi_scan import Cache  # noqa: E402
from ladder_scan import SPLIT, WINDOW, quote  # noqa: E402

UTC = dt.timezone.utc
SERIES = "KXBTC"
SEL_CPS = (1800, 900)                 # a market qualifies if its YES ask was in SEL at 30 or 15 min before close
SEL = (0.02, 0.20)
LOOKBACK = 3600                       # trades in the last hour before close
BUCKETS = [(0.01, 0.02), (0.02, 0.05), (0.05, 0.10), (0.10, 0.20), (0.20, 0.35)]
TBUCKETS = [(0, 5), (5, 15), (15, 30), (30, 60.01)]   # minutes before close
LOTS = 100
MAKER_COEF, TAKER_COEF = 0.0175, 0.07
MIN_N = 20                            # smallest cell (trades) reported
RULE = dict(lo=0.02, hi=0.10, min_c=0.02, min_t=2.58, min_usd=100.0)   # decision rule, SPEC section 7.7


def fee_pc(p, coef, mult=1.0, n=LOTS):
    """Fee per contract for one order of n contracts: coef x mult x n x p x (1-p), rounded up to the cent."""
    return math.ceil(round(coef * mult * n * p * (1 - p) * 100, 6)) / 100.0 / n


def num(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def iso_ts(s):
    return int(dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=UTC).timestamp())


def parse_trade(t):
    """[ts, yes price in dollars, contracts, taker side] from one trade print, or None."""
    side = t.get("taker_outcome_side") or t.get("taker_side")
    p = num(t.get("yes_price_dollars"))
    if p is None:
        p = num(t.get("yes_price"))
        p = None if p is None else (p / 100 if p > 1 else p)
    n = num(t.get("count_fp"), num(t.get("count")))
    ct = t.get("created_time")
    if side not in ("yes", "no") or p is None or not 0 < p < 1 or not n or not ct:
        return None
    return [iso_ts(ct), round(p, 6), n, side]


def load_ladder(path):
    """Settled KXBTC markets, and per event each market's YES asks at the selection checkpoints (streamed)."""
    settled, evq = {}, {}
    pre_s, pre_e = '{"k": "settled|%s|' % SERIES, '{"k": "ev|%s-' % SERIES
    with open(path) as f:
        for ln in f:
            if ln.startswith(pre_s):
                for m in json.loads(ln)["v"]:
                    settled[m["ticker"]] = m
            elif ln.startswith(pre_e):
                r = json.loads(ln)
                _, ev, close = r["k"].split("|")
                close = int(close)
                asks = {}
                for t, rows in r["v"]["rows"].items():
                    a = [q[1] for q in (quote(rows, close - cp) for cp in SEL_CPS) if q]
                    if a:
                        asks[t] = a
                evq[(close, ev)] = asks              # a later duplicate line replaces an earlier one
    return settled, evq


def select(settled, evq, step, max_per_event, vol=None):
    keys = sorted(k for k in evq if WINDOW[0] <= k[0] < WINDOW[1])[::max(1, step)]
    out = []
    for close, ev in keys:
        cand = []
        for t, a in evq[(close, ev)].items():
            m = settled.get(t)
            if not m or m.get("result") not in ("yes", "no"):
                continue
            ins = [x for x in a if SEL[0] <= x < SEL[1]]
            if not ins or (vol is not None and vol.get(t, 0) <= 0):
                continue
            cand.append((abs(ins[0] - 0.075), t))
        cand.sort()
        out.append((close, ev, [t for _, t in cand[:max_per_event]]))
    return out


async def volumes(c, cache):
    """Volume of every settled KXBTC market in the window (one listing, ~270 pages), or None if the field is absent."""
    key = f"vol|{SERIES}|{WINDOW[0]}|{WINDOW[1]}"
    v = cache.get(key)
    if v is None:
        nz, listed, cursor, pages = {}, 0, None, 0
        while pages < 1000:
            p = {"series_ticker": SERIES, "status": "settled", "min_settled_ts": WINDOW[0],
                 "max_settled_ts": WINDOW[1] + 86400, "limit": 1000}
            if cursor:
                p["cursor"] = cursor
            body = await c.get("/markets", params=p)
            for m in body.get("markets", []):
                vv = num(m.get("volume_fp"), num(m.get("volume")))
                if vv is not None:
                    listed += 1
                    if vv > 0:
                        nz[m["ticker"]] = vv
            cursor = body.get("cursor"); pages += 1
            if pages % 50 == 0:
                print(f"  volume listing: {pages} pages, {listed} markets", flush=True)
            if not cursor:
                break
        v = {"listed": listed, "vol": nz}
        cache.put(key, v)
    return v["vol"] if v["listed"] and v["vol"] else None


async def trades(c, cache, t, close, st):
    key = f"tr|{t}"
    v = cache.get(key)
    if v is not None:
        return v
    out, any_ok, broken = [], False, False
    for path in ("/markets/trades", "/historical/trades"):
        cursor, pages = None, 0
        while pages < 30:
            p = {"ticker": t, "min_ts": close - LOOKBACK, "max_ts": close, "limit": 1000}
            if cursor:
                p["cursor"] = cursor
            try:
                body = await c.get(path, params=p)
            except Exception as e:  # noqa: BLE001
                broken |= getattr(e, "status", None) not in (400, 404)   # 429 give-up, server or network error: don't save
                st["err"] += 1
                if st["err"] <= 3:
                    print(f"  {path} failed for {t}: {str(e)[:100]}", flush=True)
                break
            any_ok = True; st["calls"] += 1; st["hist"] += path.startswith("/historical")
            raw = body.get("trades", []) or []
            if raw and st["sample"] is None:
                st["sample"] = raw[0]
            for tr in raw:
                r = parse_trade(tr)
                if r:
                    out.append(r)
                else:
                    st["bad"] += 1
            cursor = body.get("cursor"); pages += 1
            if not cursor:
                break
        if out:
            break
    if any_ok and not broken:          # a market is saved only when every request it needed answered
        cache.put(key, out)
    return out


def wcluster(vals, wts, groups, n=2000, seed=7):
    """Contract-weighted mean and day-clustered bootstrap SE (nan with fewer than 2 days)."""
    by = defaultdict(lambda: [0.0, 0.0])
    for v, w, g in zip(vals, wts, groups):
        by[g][0] += v * w; by[g][1] += w
    sums = list(by.values()); k = len(sums)
    W = sum(wts); mu = sum(v * w for v, w in zip(vals, wts)) / W
    if k < 2:
        return mu, float("nan")
    rng = random.Random(seed); ms = []
    for _ in range(n):
        s = c = 0.0
        for _ in range(k):
            x = sums[rng.randrange(k)]; s += x[0]; c += x[1]
        ms.append(s / c if c else mu)
    m = sum(ms) / n
    return mu, (sum((x - m) ** 2 for x in ms) / (n - 1)) ** 0.5


def cell(s, sign, mult, days, step):
    """s: rows (per, day, mins, p, n, side, y, event). Returns the numbers of one table line."""
    n = [r[4] for r in s]; g = [r[1] for r in s]; C = sum(n)
    pnl0 = [sign * (r[3] - r[6]) for r in s]                       # A: p - y ; B: y - p
    pnlf = [x - fee_pc(r[3], MAKER_COEF, mult) for x, r in zip(pnl0, s)]
    mu0, se0 = wcluster(pnl0, n, g)
    muf, sef = wcluster(pnlf, n, g)
    tk = -mu0 - sum(fee_pc(r[3] if sign > 0 else 1 - r[3], TAKER_COEF, mult) * r[4] for r in s) / C
    return dict(trades=len(s), C=C, hours=len({r[7] for r in s}), price=sum(r[3] * r[4] for r in s) / C,
                won=sum(r[6] * r[4] for r in s) / C, mu0=mu0, se0=se0, muf=muf, sef=sef, tk=tk,
                cpd=C / days * step, usd=sum(x * w for x, w in zip(pnlf, n)) / days * step)


def fmt(lab, d):
    t = d["mu0"] / d["se0"] if d["se0"] == d["se0"] and d["se0"] > 1e-9 else float("nan")
    return (f"      {lab:>11} {d['trades']:6d} {d['C']:9.0f} {d['hours']:5d} {d['price']:6.3f} {d['won']:6.3f} "
            f"{100*d['mu0']:+7.2f} {100*d['se0']:5.2f} {t:+6.2f} {100*d['muf']:+7.2f} {100*d['tk']:+7.2f} "
            f"{d['cpd']:8.0f} {d['usd']:+8.1f}")


HEAD = (f"      {'trade price':>11} {'trades':>6} {'contracts':>9} {'hours':>5} {'price':>6} {'won':>6} {'maker c':>7} "
        f"{'SE':>5} {'t':>6} {'mk-fee':>7} {'buyer c':>7} {'ctr/day':>8} {'$/day':>8}")


def analyse(rows, mult, step, days, lines):
    lines.append("\n  maker c = maker profit per contract, no maker fee; mk-fee = after the 0.0175 maker fee; buyer c = the taker's"
                 "\n  side after the taker fee; ctr/day and $/day = all makers together per day (after maker fee), scaled x"
                 f"{step} for the sampled hours. SE clustered by day.")
    for role, side, sign, title in (("A", "yes", +1, "maker SOLD the long shot (taker bought YES at p): maker P&L = p - result"),
                                    ("B", "no", -1, "maker BOUGHT the long shot (taker bought NO at 1-p): maker P&L = result - p")):
        lines.append(f"\n  {role}: {title}")
        for per, pname in ((0, "Sep 23-Oct 31 (find)"), (1, "Nov 1-28 (confirm)")):
            lines.append(f"    {pname}:")
            lines.append(HEAD)
            for lo, hi in BUCKETS:
                s = [r for r in rows if r[0] == per and r[5] == side and lo <= r[3] < hi]
                if len(s) >= MIN_N:
                    lines.append(fmt(f"{lo:.2f}-{hi:.2f}", cell(s, sign, mult, days[per], step)))
            if role == "A":
                for lo, hi in TBUCKETS:
                    s = [r for r in rows if r[0] == per and r[5] == side and RULE["lo"] <= r[3] < RULE["hi"] and lo <= r[2] < hi]
                    if len(s) >= MIN_N:
                        lines.append(fmt(f"{int(lo)}-{int(hi)} min", cell(s, sign, mult, days[per], step)))
    lines.append(f"\n  Decision rule (SPEC 7.7, set before the run): build a PAPER maker bot only if, for A at trade prices "
                 f"{100*RULE['lo']:.0f}-{100*RULE['hi']:.0f}c,\n  maker profit after the maker fee >= +{100*RULE['min_c']:.1f}c/contract "
                 f"with t >= {RULE['min_t']} in BOTH periods, and all makers together earned >= ${RULE['min_usd']:.0f}/day in both.")
    ok = True
    for per, pname in ((0, "Sep-Oct"), (1, "Nov")):
        s = [r for r in rows if r[0] == per and r[5] == "yes" and RULE["lo"] <= r[3] < RULE["hi"]]
        if not s:
            lines.append(f"    {pname}: no trades"); ok = False; continue
        d = cell(s, +1, mult, days[per], step)
        t = d["muf"] / d["sef"] if d["sef"] == d["sef"] and d["sef"] > 1e-9 else float("nan")
        good = d["muf"] >= RULE["min_c"] and t >= RULE["min_t"] and d["usd"] >= RULE["min_usd"]
        ok &= good
        lines.append(f"    {pname}: {100*d['muf']:+.2f}c/contract after maker fee (t {t:+.2f}), {d['C']:,.0f} contracts in sample, "
                     f"all makers ~${d['usd']:,.0f}/day, ~{d['cpd']:,.0f} contracts/day -> {'meets' if good else 'fails'}")
    lines.append(f"    VERDICT: {'PASS - worth a paper maker test' if ok else 'FAIL - no maker lead here'}")


async def run(c, a):
    cache = Cache(os.path.join(a.data, "derived", "range_maker"), "range_maker")   # one cache: smoke downloads are reused
    lines = [f"range_maker {'(SMOKE) ' if a.smoke else ''}run {dt.datetime.now(UTC).isoformat()[:19]}Z, KXBTC closes "
             f"{dt.datetime.fromtimestamp(WINDOW[0], UTC).date()} -> {dt.datetime.fromtimestamp(WINDOW[1] - 1, UTC).date()}"]
    lpath = os.path.join(a.data, "derived", "ladder", "ladder.jsonl")
    if not os.path.exists(lpath):
        lines.append(f"missing {lpath}: run ladder_scan.py first")
        return lines
    print("reading the ladder cache (a minute or two) ...", flush=True)
    settled, evq = load_ladder(lpath)
    info = (await c.get(f"/series/{SERIES}")).get("series", {})
    mult = num(info.get("fee_multiplier"), 1.0) or 1.0
    lines.append(f"{SERIES}: fee_type {info.get('fee_type')!r}, fee multiplier {mult:g}; ladder cache {len(settled)} settled "
                 f"markets, {len(evq)} events")
    vol = None if a.no_volume else await volumes(c, cache)
    lines.append("volume filter: " + (f"{len(vol)} markets traded at least once" if vol else "not available (all candidates kept)"))
    sel = select(settled, evq, a.events_step, a.max_per_event, vol)
    if a.smoke and sel:
        sel = [sel[i] for i in sorted({int(j * (len(sel) - 1) / 5) for j in range(6)})]
    n_m = sum(len(x[2]) for x in sel)
    days = {0: len({dt.datetime.fromtimestamp(x[0], UTC).date() for x in sel if x[0] < SPLIT}) or 1,
            1: len({dt.datetime.fromtimestamp(x[0], UTC).date() for x in sel if x[0] >= SPLIT}) or 1}
    lines.append(f"selected: every {a.events_step} hourly event -> {len(sel)} events ({days[0]} days Sep-Oct, {days[1]} Nov), "
                 f"{n_m} markets with YES ask {100*SEL[0]:.0f}-{100*SEL[1]:.0f}c at 30 or 15 min before close")
    print(f"{n_m} markets to fetch: about {n_m / max(a.rate / 10, 0.1) / 60:.0f} min at --rate {a.rate:g}", flush=True)
    rows, st = [], {"calls": 0, "err": 0, "bad": 0, "hist": 0, "sample": None}
    for i, (close, ev, ts) in enumerate(sel):
        per = 0 if close < SPLIT else 1
        day = dt.datetime.fromtimestamp(close, UTC).date().isoformat()
        before = len(rows)
        for t in ts:
            y = 1 if settled[t]["result"] == "yes" else 0
            for ts_, p, n, side in await trades(c, cache, t, close, st):
                if close - LOOKBACK <= ts_ <= close:
                    rows.append((per, day, (close - ts_) / 60, p, n, side, y, ev))
        if a.smoke:
            lines.append(f"  smoke {ev}: {len(ts)} markets, {len(rows) - before} trades in the last hour")
        elif (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(sel)} events, {len(rows)} trades", flush=True)
    lines.append(f"trade calls {st['calls']} (historical tier {st['hist']}), failed {st['err']}, unparsed prints {st['bad']}; "
                 f"trades kept {len(rows)}, contracts {sum(r[4] for r in rows):,.0f}")
    if st["sample"] is not None:
        lines.append(f"first raw trade fields: {sorted(st['sample'])}")
    if rows:
        analyse(rows, mult, a.events_step, days, lines)
    return lines


# ---------------------------------------------------------------------------------------------- offline self-test
class FakeClient:
    """Two hourly range events (Oct, Nov), 4 markets each: two long shots, one favourite, one long shot with no volume."""
    def __init__(self):
        self.asked = []
        self.closes = {"KXBTC-26OCT0517": int(dt.datetime(2026, 10, 5, 21, tzinfo=UTC).timestamp()),
                       "KXBTC-26NOV0912": int(dt.datetime(2026, 11, 9, 17, tzinfo=UTC).timestamp())}
        self.mk = {}                                # ticker -> (event, ask, result, volume)
        for e in self.closes:
            for j, (ask, res, v) in enumerate([(0.07, "no", 100), (0.06, "yes", 50), (0.95, "no", 10), (0.08, "no", 0)]):
                self.mk[f"{e}-B{j}"] = (e, ask, res, v)

    def ladder_lines(self):
        iso = lambda ts: dt.datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", "Z")  # noqa: E731
        st = [{"ticker": t, "event_ticker": e, "close_time": iso(self.closes[e]), "result": r} for t, (e, _, r, _) in self.mk.items()]
        out = [json.dumps({"k": f"settled|KXBTC|{WINDOW[0]}|{WINDOW[1]}", "v": st}),
               json.dumps({"k": f"settled|KXBTCD|{WINDOW[0]}|{WINDOW[1]}", "v": []})]
        for e, close in self.closes.items():
            rows = {t: [[ts, max(0.0, ask - 0.05), ask] for ts in range(close - 3780, close + 1, 60)]
                    for t, (ee, ask, _, _) in self.mk.items() if ee == e}
            out.append(json.dumps({"k": f"ev|{e}|{close}", "v": {"calls": 1, "rows": rows}}))
        return out

    async def get(self, path, params=None):
        self.asked.append((path, (params or {}).get("ticker")))
        if path == "/series/KXBTC":
            return {"series": {"ticker": "KXBTC", "fee_type": "quadratic", "fee_multiplier": 1}}
        if path == "/markets":
            return {"markets": [{"ticker": t, "volume_fp": f"{v:.2f}"} for t, (_, _, _, v) in self.mk.items()], "cursor": ""}
        if path == "/markets/trades":
            t = params["ticker"]; e = self.mk[t][0]; close = self.closes[e]
            iso = lambda ts: dt.datetime.fromtimestamp(ts, UTC).isoformat().replace("+00:00", ".123Z")  # noqa: E731
            tr = []
            if t.endswith("-B0"):                   # result no
                tr = [{"taker_side": "yes", "yes_price_dollars": "0.0700", "count_fp": "10.00", "created_time": iso(close - 600)},
                      {"taker_side": "no", "yes_price": 6, "count": 5, "created_time": iso(close - 1200)},
                      {"taker_side": "yes", "yes_price_dollars": "0.0700", "count_fp": "3.00", "created_time": iso(close - 7200)}]
            elif t.endswith("-B1"):                 # result yes
                tr = [{"taker_side": "yes", "yes_price_dollars": "0.0600", "count_fp": "4.00", "created_time": iso(close - 300)}]
            return {"trades": [x for x in tr if params["min_ts"] <= iso_ts(x["created_time"]) <= params["max_ts"]], "cursor": ""}
        raise KeyError(path)

    async def aclose(self):
        pass


def selftest():
    import tempfile
    global MIN_N
    MIN_N = 1
    d = tempfile.mkdtemp(); os.makedirs(os.path.join(d, "derived", "ladder"))
    fc = FakeClient()
    open(os.path.join(d, "derived", "ladder", "ladder.jsonl"), "w").write("\n".join(fc.ladder_lines()) + "\n")
    a = argparse.Namespace(smoke=False, rate=10, events_step=1, max_per_event=12, no_volume=False, data=d)
    lines = asyncio.run(run(fc, a))
    print("\n".join(lines))
    txt = "\n".join(lines)
    fetched = {t for p, t in fc.asked if p == "/markets/trades"}
    assert not any(t.endswith(("-B2", "-B3")) for t in fetched), ("favourite or zero-volume market fetched", fetched)
    assert len(fetched) == 4 and "trades kept 6" in txt, (fetched, txt)
    # A, 0.05-0.10 bucket, each period: 10 @ 0.07 lost by YES (+0.07) and 4 @ 0.06 won by YES (-0.94)
    a_rows = [ln.split() for ln in lines if ln.strip().startswith("0.05-0.10")]
    exp_a = 100 * (10 * 0.07 + 4 * (0.06 - 1)) / 14
    assert len(a_rows) == 4 and abs(float(a_rows[0][6]) - exp_a) < 0.01, (a_rows, exp_a)
    assert a_rows[0][1] == "2" and float(a_rows[0][2]) == 14
    exp_af = exp_a - 100 * (10 * fee_pc(0.07, MAKER_COEF) + 4 * fee_pc(0.06, MAKER_COEF)) / 14
    assert abs(float(a_rows[0][9]) - exp_af) < 0.01, (a_rows[0], exp_af)
    # B: taker bought NO at 0.94 (yes 0.06), result no -> maker who bought YES lost 6c
    assert abs(float(a_rows[2][6]) + 6.0) < 0.01, a_rows[2]
    assert "VERDICT: FAIL" in txt
    assert parse_trade({"taker_side": "no", "yes_price": 6, "count": 5, "created_time": "2026-10-05T20:40:00Z"})[1:] == [0.06, 5.0, "no"]
    assert parse_trade({"taker_side": "buy", "yes_price": 6, "count": 5, "created_time": "2026-10-05T20:40:00Z"}) is None
    assert abs(fee_pc(0.07, MAKER_COEF) - 0.0012) < 1e-9 and abs(fee_pc(0.5, TAKER_COEF) - 0.0175) < 1e-9
    print("\nSELFTEST OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="6 events with diagnostics")
    ap.add_argument("--rate", type=float, default=10, help="read tokens/s (10 per request); 10 leaves room for the recorder")
    ap.add_argument("--events-step", type=int, default=4, help="use every Nth hourly event (4 = a quarter of the hours)")
    ap.add_argument("--max-per-event", type=int, default=12, help="most long-shot markets per event")
    ap.add_argument("--no-volume", action="store_true", help="skip the volume listing (fetch trades for every candidate)")
    ap.add_argument("--data", default="data")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    sys.path.insert(0, "src")
    from kbot.kalshi.rest import ReadOnlyClient

    async def go():
        c = ReadOnlyClient("prod", None, tokens_per_s=a.rate)
        try:
            lines = await run(c, a)
        finally:
            await c.aclose()
        out = os.path.join(a.data, "derived", "range_maker", f"range_maker_{'smoke_' if a.smoke else ''}report.txt")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        open(out, "w").write("\n".join(lines) + "\n")
        print("\n".join(lines)); print(f"\nreport: {out}")
    asyncio.run(go())


if __name__ == "__main__":
    main()
