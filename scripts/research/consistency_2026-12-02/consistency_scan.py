"""Cross-market consistency scanner for Kalshi's Bitcoin markets (2026-12-02; exploratory, read-only, research only).

Idea: Kalshi sells the same Bitcoin outcome in several series that are traded by different crowds:
  - KXBTC15M (15-min), KXBTCD (hourly "above $X"), KXBTC (hourly ranges), year-end ranges;
  - "touch" markets: KXBTCMAXM / KXBTCMINM (how high / low this month), KXBTCMAXY / KXBTCMINY (this year).
Some prices must obey simple rules no matter what Bitcoin does. When the rule is broken, buying the two (or more)
sides pays at least $1 per set in every outcome, so the gap is profit before fees. The rules checked:
  ladder     within one event, P(above a lower price) >= P(above a higher price) (mirror for "below").
  period     a touch over a longer period >= the same touch over a period inside it (2026 >= December);
             EQUAL when both are still open and only the shorter period is left (in December: year == month).
  touch>=end touching $X at some point >= finishing above $X at the end of the same period.
  same-min   terminal markets settling on the same minute (e.g. KXBTC15M at :00 and the hourly ladder):
             P(above a lower price) >= P(above a higher price). The hourly ladder uses a trimmed 60-s average and
             KXBTC15M a simple one, so strikes closer than BASIS_TOL dollars are skipped (near-arbitrage, not exact).
  sum<1/>1   an event whose ranges cover every price: the YES asks must not add up to less than $1, and
             the YES bids must not add up to more than $1.
Candidates are found from the /markets list quotes, then re-checked on the order books of all legs fetched at the
same moment (best price and contracts available), with taker fees 0.07 x multiplier x n x p x (1-p) per leg rounded
up to the cent. Gaps on markets closing within FAST_H hours can be timing artefacts of the snapshot.

  .venv/bin/python scripts/research/consistency_2026-12-02/consistency_scan.py                      # one snapshot (~1 min)
  .venv/bin/python scripts/research/consistency_2026-12-02/consistency_scan.py --every 300 --hours 24  # log for a day
  python3 scripts/research/consistency_2026-12-02/consistency_scan.py --selftest                     # offline logic check

Read-only GETs only (kbot ReadOnlyClient, no key): GET /series, GET /markets (series_ticker, status=open, cursor,
limit), GET /markets/{ticker}/orderbook (orderbook_fp.yes_dollars / no_dollars are bids; YES ask = 1 - best NO bid;
verified in docs.kalshi.com 2026-12-02). Never places orders. Reads only currently open markets (no history), so it
never touches the KXBTC15M holdout. Outputs in data/derived/consistency/.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import gzip
import json
import math
import os
import statistics
import sys
import time
from collections import defaultdict
from dataclasses import dataclass

UTC = dt.timezone.utc
try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001
    ET = dt.timezone(dt.timedelta(hours=-5))

PREFIX = "KXBTC"
SAME_CLOSE_S = 60       # terminal markets settle on the same minute if their close times are this close
BASIS_TOL = 25.0        # $: trimmed vs simple 60-s averages differ by a few dollars; skip strikes closer than this
FAST_H = 3.0            # markets closing within this many hours move fast: snapshot timing can fake a gap
MAX_LEGS_BOOK = 12      # opportunities with more legs are reported on list quotes only


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def px(m, side):
    v = num(m.get(side + "_dollars"))
    if v is None:
        v = num(m.get(side))
        if v is not None:
            v /= 100.0
    return v


def ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def fee_pc(p, mult, n):
    """Taker fee per contract for one order of n contracts at price p (0.07 x mult x n x p x (1-p), rounded up)."""
    return math.ceil(round(0.07 * mult * n * p * (1 - p) * 100, 6)) / 100.0 / n


def fmt(x):
    return "-" if x is None else f"${x:,.2f}"


def when(t):
    return dt.datetime.fromtimestamp(t, ET).strftime("%b %d %H:%M ET")


@dataclass
class Q:
    ticker: str
    series: str
    event: str
    kind: str                 # above | below | between
    lo: float | None
    hi: float | None
    touch: bool
    close: float
    bid: float | None         # best YES bid
    ask: float | None         # best YES ask
    mult: float = 1.0
    bid_n: float | None = None
    ask_n: float | None = None

    @property
    def strike(self):
        return self.lo if self.kind == "above" else self.hi

    def label(self):
        s = {"above": f"above {fmt(self.lo)}", "below": f"below {fmt(self.hi)}",
             "between": f"{fmt(self.lo)}-{fmt(self.hi)}"}[self.kind]
        return f"{self.ticker} ({s}, closes {when(self.close)})"


def clean(bid, ask):
    bid = bid if bid is not None and 0 < bid < 1 else None
    ask = ask if ask is not None and 0 < ask < 1 else None
    return bid, ask


def to_q(m, series, mult):
    st = (m.get("strike_type") or "").lower()
    fl, cp = num(m.get("floor_strike")), num(m.get("cap_strike"))
    if st in ("greater", "greater_or_equal") and fl is not None:
        kind, lo, hi = "above", fl, None
    elif st in ("less", "less_or_equal") and cp is not None:
        kind, lo, hi = "below", None, cp
    elif st == "between" and fl is not None and cp is not None:
        kind, lo, hi = "between", fl, cp
    else:
        return None
    bid, ask = px(m, "yes_bid"), px(m, "yes_ask")
    nb, na = px(m, "no_bid"), px(m, "no_ask")
    if (ask is None or not 0 < ask < 1) and nb is not None and 0 < nb < 1:
        ask = 1 - nb
    if (bid is None or not 0 < bid < 1) and na is not None and 0 < na < 1:
        bid = 1 - na
    bid, ask = clean(bid, ask)
    close = ts(m.get("close_time"))
    if close is None:
        return None
    touch = any(k in series[len(PREFIX):] for k in ("MAX", "MIN"))
    return Q(m["ticker"], series, m.get("event_ticker", ""), kind, lo, hi, touch, close, bid, ask, mult)


def period(q):
    """(start, end) for a touch market from its series suffix: ...Y = calendar year, ...M / ...MON = calendar month (ET).
    Kalshi's live monthly series are KXBTCMAXMON / KXBTCMINMON (seen 2026-12-02)."""
    tail = q.series[len(PREFIX):]
    end_et = dt.datetime.fromtimestamp(q.close - 1, ET)
    if tail.endswith("Y"):
        start = dt.datetime(end_et.year, 1, 1, tzinfo=ET)
    elif tail.endswith("M") or tail.endswith("MON"):
        start = dt.datetime(end_et.year, end_et.month, 1, tzinfo=ET)
    else:
        return None
    return start.timestamp(), q.close


@dataclass
class Opp:
    check: str
    buy: list                 # [(Q, "YES" | "NO")]
    payoff: float             # guaranteed minimum payout per set, $
    note: str = ""

    def key(self):
        return self.check + "|" + "|".join(f"{q.ticker}:{s}" for q, s in self.buy)


def leg_price(q, side):
    return q.ask if side == "YES" else (None if q.bid is None else 1 - q.bid)


def leg_size(q, side):
    return q.ask_n if side == "YES" else q.bid_n


def evaluate(o, n_max):
    prices = [leg_price(q, s) for q, s in o.buy]
    if any(p is None for p in prices):
        return None
    cost = sum(prices)
    sizes = [leg_size(q, s) for q, s in o.buy]
    cap = min(sizes) if all(x is not None for x in sizes) else None
    n = int(max(1, min(cap, n_max) if cap else n_max))
    fees = sum(fee_pc(p, q.mult, n) for p, (q, _) in zip(prices, o.buy))
    gross = o.payoff - cost
    days = max((max(q.close for q, _ in o.buy) - time.time()) / 86400, 1 / 96)
    net = gross - fees
    return {"cost": cost, "gross": gross, "fees": fees, "net": net, "n": n, "cap": cap, "days": days,
            "ret_pct": 100 * net / cost if cost > 0 else None, "fast": min(q.close for q, _ in o.buy) - time.time() < FAST_H * 3600}


def exhaustive(E):
    """True if the event's markets cover every price exactly once (one 'below' tail, ranges, one 'above' tail)."""
    lows = [r for r in E if r.kind == "below"]
    highs = [r for r in E if r.kind == "above"]
    mids = sorted([r for r in E if r.kind == "between"], key=lambda r: r.lo)
    if len(lows) != 1 or len(highs) != 1 or not mids:
        return False
    edges = [lows[0].hi] + [x for r in mids for x in (r.lo, r.hi)] + [highs[0].lo]
    return all(abs(edges[i + 1] - edges[i]) <= 1.01 for i in range(0, len(edges), 2))


def build(qs, now):
    opps = []
    by_ev = defaultdict(list)
    for q in qs:
        by_ev[q.event].append(q)
    # ladder: within one event
    for ev, L in by_ev.items():
        for kind in ("above", "below"):
            S = sorted([q for q in L if q.kind == kind], key=lambda q: q.strike)
            for i in range(len(S)):
                for j in range(i + 1, len(S)):
                    if abs(S[j].strike - S[i].strike) < 0.5:
                        continue
                    a, b = (S[i], S[j]) if kind == "above" else (S[j], S[i])
                    opps.append(Opp("ladder", [(a, "YES"), (b, "NO")], 1.0,
                                    f"P({kind} {fmt(a.strike)}) must be >= P({kind} {fmt(b.strike)})"))
    # period nesting between touch series
    T = [q for q in qs if q.touch and q.kind in ("above", "below")]
    P = {q.ticker: period(q) for q in T}
    for a in T:
        for b in T:
            if a is b or a.series == b.series or a.kind != b.kind or not P[a.ticker] or not P[b.ticker]:
                continue
            pa, pb = P[a.ticker], P[b.ticker]
            if not (pa[0] <= pb[0] and pa[1] >= pb[1] - 3600):
                continue
            if (a.kind == "above" and a.strike > b.strike + 0.5) or (a.kind == "below" and a.strike < b.strike - 0.5):
                continue
            opps.append(Opp("period", [(a, "YES"), (b, "NO")], 1.0,
                            f"{a.series} (longer period) must be >= {b.series}"))
            same = abs(a.strike - b.strike) <= 0.5 and abs(pa[1] - pb[1]) <= 7200 and pb[0] <= now
            if same:
                opps.append(Opp("period=", [(b, "YES"), (a, "NO")], 1.0,
                                f"same payoff: both open, only {b.series}'s period is left, so they must be equal"))
    # touch >= end, and range sums
    ranges = [L for L in by_ev.values() if not L[0].touch and exhaustive(L)]
    singles = [q for q in qs if not q.touch and q.kind in ("above", "below")]
    for t in T:
        for q in singles:
            if abs(q.close - t.close) <= 7200 and q.kind == t.kind and (
                    (t.kind == "above" and q.lo >= t.lo - 1) or (t.kind == "below" and q.hi <= t.hi + 1)):
                opps.append(Opp("touch>=end", [(t, "YES"), (q, "NO")], 1.0,
                                "touching a price at some point >= ending past it (settlement rules differ slightly)"))
        for E in ranges:
            if abs(E[0].close - t.close) > 7200:
                continue
            x = t.strike
            if any(r.kind == "between" and r.lo < x - 1 and r.hi > x + 1 for r in E):
                continue                                   # a range straddles the level: no exact split
            legs = [r for r in E if r.bid and ((t.kind == "above" and r.lo is not None and r.lo >= x - 1)
                    or (t.kind == "below" and r.hi is not None and r.hi <= x + 1))]
            # buying NO on the ranges past x that have a YES bid: if the end lands in one of them the touch pays,
            # so every outcome pays at least len(legs); ranges with no bid add nothing and are left out
            if legs:
                opps.append(Opp("touch>=end", [(t, "YES")] + [(r, "NO") for r in legs], float(len(legs)),
                                f"touch {t.kind} {fmt(x)} >= ending in the {len(legs)} ranges past it ({E[0].event})"))
    for E in ranges:
        opps.append(Opp("sum<1", [(r, "YES") for r in E], 1.0, f"{E[0].event}: YES asks of all {len(E)} ranges"))
        bidders = [r for r in E if r.bid]
        if len(bidders) >= 2:
            opps.append(Opp("sum>1", [(r, "NO") for r in bidders], float(len(bidders) - 1),
                            f"{E[0].event}: YES bids of {len(bidders)} ranges"))
    # same-minute terminal markets in different series
    for i, a in enumerate(singles):
        for b in singles:
            if a is b or a.series == b.series or a.kind != b.kind or abs(a.close - b.close) > SAME_CLOSE_S:
                continue
            if (a.kind == "above" and a.lo <= b.lo - BASIS_TOL) or (a.kind == "below" and a.hi >= b.hi + BASIS_TOL):
                opps.append(Opp("same-min", [(a, "YES"), (b, "NO")], 1.0,
                                "same settlement minute (trimmed vs simple average: near-arbitrage)"))
    return opps


async def list_series(c):
    body = await c.get("/series", params={"include_volume": "true"})
    out = []
    for s in body.get("series", []):
        t = s.get("ticker", "")
        if t.startswith(PREFIX):
            out.append((t, float(s.get("fee_multiplier") or 1)))
    return sorted(out)


async def open_markets(c, series):
    out, cursor = [], None
    for _ in range(20):
        p = {"series_ticker": series, "status": "open", "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        body = await c.get("/markets", params=p)
        out.extend(body.get("markets", []))
        cursor = body.get("cursor")
        if not cursor:
            break
    return out


async def book(c, q):
    """Refresh q's best YES bid / ask and the contracts at each from the order book."""
    try:
        body = await c.get(f"/markets/{q.ticker}/orderbook")
    except Exception:  # noqa: BLE001
        return False
    ob = body.get("orderbook_fp") or {}
    yes = [(num(p), num(n)) for p, n in ob.get("yes_dollars") or []]
    no = [(num(p), num(n)) for p, n in ob.get("no_dollars") or []]
    yes = [(p, n) for p, n in yes if p and n and n > 0]
    no = [(p, n) for p, n in no if p and n and n > 0]
    by, bn = (max(yes) if yes else (None, None)), (max(no) if no else (None, None))
    q.bid, q.bid_n = by
    q.ask, q.ask_n = ((1 - bn[0]), bn[1]) if bn[0] is not None else (None, None)
    q.bid, q.ask = clean(q.bid, q.ask)
    return True


async def snapshot(c, a):
    now = time.time()
    series = await list_series(c)
    qs, counts = [], {}
    for s, mult in series:
        try:
            ms = await open_markets(c, s)
        except Exception as e:  # noqa: BLE001
            counts[s] = f"failed ({str(e)[:50]})"
            continue
        got = [q for q in (to_q(m, s, mult) for m in ms) if q]
        counts[s] = f"{len(ms)} open, {len(got)} usable, fee x{mult:g}"
        qs += got
    opps = build(qs, now)
    cands = []
    for o in opps:
        ev = evaluate(o, a.contracts)
        if ev and ev["gross"] > 0:
            cands.append((ev["gross"], o))
    cands.sort(key=lambda x: -x[0])
    checked = []
    for _, o in cands[: a.max_verify]:
        if len(o.buy) <= MAX_LEGS_BOOK:
            fresh = [Q(**{**q.__dict__}) for q, _ in o.buy]        # copies: each opp gets its own simultaneous books
            oks = await asyncio.gather(*(book(c, q) for q in fresh))
            o2 = Opp(o.check, [(fq, s) for fq, (_, s) in zip(fresh, o.buy)], o.payoff, o.note)
            ev = evaluate(o2, a.contracts)
            checked.append((o2, ev, "book" if all(oks) else "book (some legs failed)"))
        else:
            checked.append((o, evaluate(o, a.contracts), "list quotes only"))
    equal_pairs = [o for o in opps if o.check == "period="]
    return {"t": now, "qs": qs, "counts": counts, "n_opps": len(opps), "cands": cands, "checked": checked,
            "equal": equal_pairs, "by_check": count_by_check(opps)}


def count_by_check(opps):
    d = defaultdict(int)
    for o in opps:
        d[o.check] += 1
    return dict(d)


def describe(o, ev, how):
    lines = [f"  [{o.check}] {o.note}"]
    for q, s in o.buy:
        p = leg_price(q, s)
        n = leg_size(q, s)
        lines.append(f"      buy {s:<3} {q.label()} at {'-' if p is None else f'{100*p:.1f}c'}"
                     f"{'' if n is None else f' ({n:,.0f} available)'}")
    if ev is None:
        lines.append(f"      ({how}) gap gone: a leg has no price")
        return lines
    cap = "?" if ev["cap"] is None else f"{ev['cap']:,.0f}"
    lines.append(f"      ({how}) cost {100*ev['cost']:.1f}c, pays at least {100*o.payoff:.0f}c -> gap {100*ev['gross']:+.1f}c, "
                 f"taker fees {100*ev['fees']:.1f}c at {ev['n']} sets, net {100*ev['net']:+.1f}c per set; sets available {cap}; "
                 f"money back in {ev['days']:.1f} days ({ev['ret_pct']:+.2f}% on cost)"
                 + ("; FAST market: may be snapshot timing" if ev["fast"] else ""))
    return lines


def report(snap, a):
    L = [f"consistency_scan snapshot {dt.datetime.fromtimestamp(snap['t'], UTC).isoformat()[:19]}Z "
         f"({when(snap['t'])})", "", "Series (open markets):"]
    for s, v in snap["counts"].items():
        L.append(f"  {s}: {v}")
    L.append(f"\nRules checked: {snap['n_opps']} " + ", ".join(f"{k} {v}" for k, v in sorted(snap['by_check'].items())))
    L.append(f"Broken on list quotes (gap > 0 before fees): {len(snap['cands'])}; re-checked on order books: {len(snap['checked'])}")
    good = [(o, ev, h) for o, ev, h in snap["checked"] if ev and ev["gross"] > 0]
    net = [(o, ev, h) for o, ev, h in good if ev["net"] > 0]
    L.append(f"Still broken on the books: {len(good)}; profitable after taker fees: {len(net)}")
    if good:
        L.append("\nStill broken on the order books (best first):")
        for o, ev, h in sorted(good, key=lambda x: -x[1]["net"]):
            L += describe(o, ev, h)
    gone = [(o, ev, h) for o, ev, h in snap["checked"] if not ev or ev["gross"] <= 0]
    if gone:
        L.append(f"\nGaps that disappeared on the order books ({len(gone)}): list quotes were stale or one-sided.")
        for o, ev, h in gone[:5]:
            L += describe(o, ev, h)
    if snap["equal"]:
        L.append("\nSame-payoff pairs (must be priced the same), on list quotes:")
        for o in snap["equal"]:
            b, a2 = o.buy[0][0], o.buy[1][0]
            L.append(f"  {b.ticker} bid/ask {c2(b.bid)}/{c2(b.ask)}  vs  {a2.ticker} bid/ask {c2(a2.bid)}/{c2(a2.ask)}")
    return L


def c2(x):
    return "-" if x is None else f"{100*x:.0f}c"


def save(snap, a, root):
    os.makedirs(root, exist_ok=True)
    stamp = dt.datetime.fromtimestamp(snap["t"], UTC).strftime("%Y%m%dT%H%M%SZ")
    with gzip.open(os.path.join(root, f"quotes_{stamp}.jsonl.gz"), "wt") as f:
        for q in snap["qs"]:
            f.write(json.dumps({k: getattr(q, k) for k in ("ticker", "series", "event", "kind", "lo", "hi", "touch",
                                                          "close", "bid", "ask")}) + "\n")
    with open(os.path.join(root, "opps.jsonl"), "a") as f:
        for o, ev, how in snap["checked"]:
            f.write(json.dumps({"t": snap["t"], "key": o.key(), "check": o.check, "note": o.note, "how": how,
                                "legs": [[q.ticker, s, leg_price(q, s), leg_size(q, s)] for q, s in o.buy],
                                "payoff": o.payoff, "ev": ev}) + "\n")
    return stamp


def loop_summary(path, t0):
    rows = [json.loads(x) for x in open(path) if x.strip()]
    rows = [r for r in rows if r["t"] >= t0]
    by = defaultdict(list)
    for r in rows:
        if r["ev"] and r["ev"]["gross"] > 0:
            by[r["key"]].append(r)
    L = [f"\nAcross the run: {len(by)} distinct broken rules seen on the books."]
    items = sorted(by.items(), key=lambda kv: -max(r["ev"]["net"] for r in kv[1]))
    for k, rs in items[:25]:
        nets = [100 * r["ev"]["net"] for r in rs]
        caps = [r["ev"]["cap"] or 0 for r in rs]
        L.append(f"  {rs[0]['check']}: seen in {len(rs)} snapshots ({when(rs[0]['t'])} -> {when(rs[-1]['t'])}), "
                 f"net per set median {statistics.median(nets):+.1f}c, best {max(nets):+.1f}c, max sets {max(caps):,.0f}")
        L.append(f"      {' + '.join(f'{s} {t}' for t, s, _, _ in rs[0]['legs'])}")
    return L


async def run(c, a):
    root = os.path.join(a.data, "derived", "consistency")
    t0, end = time.time(), time.time() + a.hours * 3600
    while True:
        snap = await snapshot(c, a)
        stamp = save(snap, a, root)
        lines = report(snap, a)
        out = os.path.join(root, f"report_{stamp}.txt")
        open(out, "w").write("\n".join(lines) + "\n")
        print("\n".join(lines)); print(f"\nreport: {out}", flush=True)
        if a.every <= 0 or time.time() + a.every > end:
            break
        await asyncio.sleep(max(1.0, a.every - (time.time() - snap["t"])))
    if a.every > 0:
        L = loop_summary(os.path.join(root, "opps.jsonl"), t0)
        out = os.path.join(root, f"loop_summary_{dt.datetime.fromtimestamp(t0, UTC).strftime('%Y%m%dT%H%M%SZ')}.txt")
        open(out, "w").write("\n".join(L) + "\n")
        print("\n".join(L)); print(f"\nsummary: {out}")


# ---------------------------------------------------------------------------------------------- offline self-test
class FakeClient:
    """Synthetic markets shaped like the Kalshi BTC page on 2026-12-01 6 pm ET, plus planted breaks."""
    def __init__(self):
        ye = "2027-01-01T05:00:00Z"
        hr = "2026-12-02T21:00:00Z"

        def m(t, ev, st, fl=None, cp=None, b=None, a=None, close=ye):
            return {"ticker": t, "event_ticker": ev, "strike_type": st, "floor_strike": fl, "cap_strike": cp,
                    "yes_bid_dollars": None if b is None else f"{b:.4f}", "yes_ask_dollars": None if a is None else f"{a:.4f}",
                    "close_time": close}
        self.markets = {
            "KXBTCMINM": [m("MINM-55", "KXBTCMINM-26DEC", "less", cp=55000, b=.52, a=.53),
                          m("MINM-50", "KXBTCMINM-26DEC", "less", cp=50000, b=.22, a=.23)],
            "KXBTCMINY": [m("MINY-55", "KXBTCMINY-26", "less", cp=55000, b=.56, a=.57),
                          m("MINY-50", "KXBTCMINY-26", "less", cp=50000, b=.25, a=.26),
                          m("MINY-40", "KXBTCMINY-26", "less", cp=40000, b=.03, a=.04)],
            "KXBTCMAXY": [m("MAXY-120", "KXBTCMAXY-26", "greater", fl=120000, a=.01),
                          m("MAXY-130", "KXBTCMAXY-26", "greater", fl=130000, b=.02, a=.03)],
            "KXBTCY": [m("Y-B20", "KXBTCY-26", "less", cp=19999.99, a=.01),
                       m("Y-20", "KXBTCY-26", "between", 20000, 39999.99, .05, .06),
                       m("Y-40", "KXBTCY-26", "between", 40000, 59999.99, .35, .36),
                       m("Y-60", "KXBTCY-26", "between", 60000, 79999.99, .48, .49),
                       m("Y-T80", "KXBTCY-26", "greater", fl=80000, b=.03, a=.04)],
            "KXBTCD": [m("D-6000", "KXBTCD-26DEC0216", "greater", fl=59999.99, b=.60, a=.61, close=hr),
                       m("D-6025", "KXBTCD-26DEC0216", "greater", fl=60249.99, b=.45, a=.46, close=hr),
                       m("D-6050", "KXBTCD-26DEC0216", "greater", fl=60499.99, b=.47, a=.48, close=hr)],
            "KXBTC15M": [m("15M", "KXBTC15M-26DEC021600", "greater_or_equal", fl=60100.0, b=.62, a=.63, close=hr)],
        }
        self.by_t = {x["ticker"]: x for v in self.markets.values() for x in v}

    async def get(self, path, params=None):
        if path == "/series":
            return {"series": [{"ticker": t, "fee_multiplier": 1} for t in self.markets] + [{"ticker": "KXETH15M"}]}
        if path == "/markets":
            return {"markets": self.markets.get(params["series_ticker"], []), "cursor": ""}
        if path.endswith("/orderbook"):
            x = self.by_t[path.split("/")[2]]
            b, a = num(x["yes_bid_dollars"]), num(x["yes_ask_dollars"])
            return {"orderbook_fp": {"yes_dollars": [] if b is None else [[f"{b:.4f}", "100.00"]],
                                     "no_dollars": [] if a is None else [[f"{1 - a:.4f}", "250.00"]]}}
        raise KeyError(path)

    async def aclose(self):
        pass


def selftest():
    a = argparse.Namespace(contracts=100, max_verify=40, every=0, hours=0, data="/tmp/consistency_selftest")
    snap = asyncio.run(snapshot(FakeClient(), a))
    print("\n".join(report(snap, a)))
    found = {o.check for o, ev, _ in snap["checked"] if ev and ev["gross"] > 0}
    want = {"period=", "ladder", "sum<1", "touch>=end", "same-min"}
    assert want <= found, f"missing {want - found}"
    eq = [ev for o, ev, _ in snap["checked"] if o.check == "period=" and o.buy[0][0].ticker == "MINM-55"]
    assert eq and abs(eq[0]["gross"] - 0.03) < 1e-9, eq          # buy month YES 53c + year NO 44c = 97c
    lad = [ev for o, ev, _ in snap["checked"] if o.check == "ladder" and o.buy[0][0].ticker == "D-6025"]
    assert lad and abs(lad[0]["gross"] - 0.01) < 1e-9 and lad[0]["cap"] == 100, lad
    s1 = [ev for o, ev, _ in snap["checked"] if o.check == "sum<1"]
    assert s1 and abs(s1[0]["gross"] - 0.04) < 1e-9, s1
    assert abs(fee_pc(0.53, 1, 100) - 0.0175) < 1e-9 and abs(fee_pc(0.95, 1, 1) - 0.01) < 1e-9
    print("\nSELFTEST OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--every", type=float, default=0, help="seconds between snapshots (0 = one snapshot)")
    ap.add_argument("--hours", type=float, default=0, help="how long to keep snapshotting with --every")
    ap.add_argument("--contracts", type=int, default=100, help="sets per order used for fee rounding")
    ap.add_argument("--max-verify", type=int, default=40, help="most candidate gaps re-checked on order books per snapshot")
    ap.add_argument("--rate", type=float, default=30, help="read tokens/s (10 per request); keep low, the recorder shares the limit")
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
            await run(c, a)
        finally:
            await c.aclose()
    asyncio.run(go())


if __name__ == "__main__":
    main()
