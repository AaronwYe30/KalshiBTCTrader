#!/usr/bin/env python3
"""Month-by-month simulation of every 15-minute rule tested so far (rerun_all.py's 29 + the overnight favourite), full
history Dec 10 2025 -> Dec 3 2026, three bet sizes, start $1,000. Reads ~/work/bets_all.json (rerun_all.py DUMP=1).
Writes docs/research/dig_2026-12-04/sim_all.json and prints a summary.
Prices: every bet +0.3c (archive gap/latency), except KalshiBot rules whose own definition already adds +1c.
Sizes: flat 100 contracts; quarter Kelly with hindsight (edge = the rule's own full-year average; best case);
quarter Kelly in real time (each month sized from the rule's earlier months only; needs >= 100 earlier bets; no bets
while that estimate is <= 0). Kelly fraction per bet f = edge / (1 - all-in cost) / 4, at most 25% of the balance,
at most 1,000 contracts. 'Chance of a losing year' = share of 4,000 resamples of the rule's trading days (with
replacement, same number of days) whose flat-100 total is below 0: what this year's spread of results implies."""
import json, math, os, datetime as dt
from collections import defaultdict
from zoneinfo import ZoneInfo
import numpy as np
W = os.path.expanduser('~/work'); REPO = os.path.expanduser('~/mnt/KalshiBTCTrader'); ET = ZoneInfo('America/New_York')
B = json.load(open(f'{W}/bets_all.json'))
B['Overnight favourite (candidate)'] = [x for x in B['FAV90 at 10 min left'] if dt.datetime.fromtimestamp((x[0] - 600000) / 1000, ET).hour < 6]
MONTHS = ['2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11', '2026-12']
RECENT = '2026-06'
order_fee = lambda n, p: math.ceil(round(0.07 * n * p * (1 - p) * 100, 9)) / 100
fee10 = lambda p: order_fee(10, p) / 10
rng = np.random.default_rng(7)

def month(c): return dt.datetime.fromtimestamp(c / 1000, ET).strftime('%Y-%m')

def kelly_run(bets, edge_for_month, B0=1000.0):
    bal = B0; peak = B0; mdd = 0.0; mon = defaultdict(float); nb = 0
    for c, sd, p, w in bets:
        m = month(c); e = edge_for_month(m)
        if e is None or e <= 0: continue
        cost = p + 0.07 * p * (1 - p)
        if cost >= 0.999: continue                      # price + margin at the ceiling: nothing to win
        f = min(0.25, e / (1 - cost) / 4)
        n = min(1000, int(f * bal / p))
        if n <= 0: continue
        pnl = (n * (1 - p) if w else -n * p) - order_fee(n, p); bal += pnl; mon[m] += pnl; nb += 1
        peak = max(peak, bal); mdd = min(mdd, bal / peak - 1)
    return dict(monthly=[round(mon[m], 2) for m in MONTHS], total=round(bal - B0, 2), end=round(bal, 2), worst_drop_pct=round(100 * mdd, 1), bets=nb)

out = []
for name, raw in B.items():
    pen = 0.0 if name.startswith('KalshiBot') else 0.003
    bets = sorted([(c, sd, p + pen, w) for c, sd, p, w in raw])
    if len(bets) < 20: continue
    p = np.array([x[2] for x in bets]); w = np.array([x[3] for x in bets]); per = w - p - np.array([fee10(q) for q in p])
    days = np.array([x[0] // 86400000 for x in bets]); mons = [month(x[0]) for x in bets]
    g = defaultdict(list)
    for v, d in zip(per, days): g[d].append(v)
    S = np.array([sum(v) for v in g.values()]); nn = np.array([len(v) for v in g.values()]); mu = per.mean(); D = len(S)
    se = math.sqrt(D / (D - 1) * ((S - mu * nn) ** 2).sum()) / len(per)
    # flat 100 contracts
    flat = np.array([(100 * (1 - q) if ww else -100 * q) - order_fee(100, q) for q, ww in zip(p, w)])
    fm = defaultdict(float)
    for v, m in zip(flat, mons): fm[m] += v
    cum = np.cumsum(flat); mdd = float((cum - np.maximum.accumulate(np.r_[0, cum])[1:]).min())
    # chance of a losing year: resample trading days
    fd = defaultdict(float)
    for v, d in zip(flat, days): fd[d] += v
    dv = np.array(list(fd.values())); sims = dv[rng.integers(0, len(dv), (4000, len(dv)))].sum(1)
    # recent months
    rec = per[np.array([m >= RECENT for m in mons])]
    rd = np.array([v for d, v in fd.items() if month(d * 86400000 + 43200000) >= RECENT])
    lose_recent = round(100 * float((rd[rng.integers(0, len(rd), (4000, 2 * len(rd)))].sum(1) < 0).mean()), 1) if len(rd) >= 20 else None
    # Kelly: hindsight and real time
    hind = kelly_run(bets, lambda m, e=mu: e)
    by_m = defaultdict(list)
    for v, m in zip(per, mons): by_m[m].append(v)
    LE = {}
    for m in MONTHS:
        prior = [v for mm in MONTHS if mm < m for v in by_m.get(mm, [])]
        LE[m] = float(np.mean(prior)) if len(prior) >= 100 else None
    live_r = kelly_run(bets, LE.get)
    out.append(dict(name=name, bets=len(bets), won=round(float(w.mean()), 4), price=round(float(p.mean() - pen), 4), cents=round(100 * mu, 2),
                    t=round(mu / se, 2), recent_cents=round(100 * float(rec.mean()), 2) if len(rec) else None, recent_bets=int(len(rec)),
                    lose_year_pct=round(100 * float((sims < 0).mean()), 1), lose_year_recent_pct=lose_recent,
                    flat=dict(monthly=[round(fm[m], 2) for m in MONTHS], total=round(float(flat.sum()), 2), worst_drop_usd=round(mdd, 2),
                              cost_per_bet=round(100 * float(p.mean()), 2)),
                    qk_hindsight=hind, qk_live=live_r,
                    months_positive=sum(1 for m in MONTHS if fm.get(m, 0) > 0), months_traded=sum(1 for m in MONTHS if m in fm)))
out.sort(key=lambda r: -r['flat']['total'])
json.dump(dict(months=MONTHS, generated=dt.datetime.utcnow().isoformat()[:19] + 'Z', rules=out), open(f'{REPO}/docs/research/dig_2026-12-04/sim_all.json', 'w'), indent=1)
print(f"{'rule':<42}{'bets':>6}{'c':>7}{'t':>6}{'recent':>7}{'lose%':>6}{'flat$':>9}{'mdd$':>8}{'QKhind$':>10}{'QKlive$':>9}{'+mo':>5}")
for r in out:
    print(f"{r['name'][:41]:<42}{r['bets']:>6}{r['cents']:+7.2f}{r['t']:+6.2f}{(r['recent_cents'] if r['recent_cents'] is not None else float('nan')):+7.2f}{r['lose_year_pct']:6.1f}"
          f"{r['flat']['total']:+9.0f}{r['flat']['worst_drop_usd']:+8.0f}{r['qk_hindsight']['total']:+10.0f}{r['qk_live']['total']:+9.0f}{r['months_positive']:>3}/{r['months_traded']}")
