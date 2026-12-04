#!/usr/bin/env python3
"""candle_check.py -- does Kalshi's 1-minute candle archive match what we recorded ourselves?

Why: the backfill test (SPEC 7.8, D-041/D-042) prices every bet from Kalshi's archived 1-minute
candles. Before trusting 9.5 months of candles, compare them with the 5 days (Nov 29 -> Dec 4)
where we also have our own second-by-second order-book recording.

Runs on the analysis VM from ~/work, after the owner has run on the Mac:
  .venv/bin/python scripts/research/backfill_2026-12-03/backfill.py --recorded
Inputs:
  ~/mnt/KalshiBTCTrader/data/derived/backfill/backfill.jsonl  candles for the recorded days
  ~/work/ext/<date_hour>/tick.csv   recorded YES bid/ask and sizes, 1 Hz (from ext.py)
  ~/work/ext/<date_hour>/life.csv   close time and result of each market
Output: docs/research/candle_check_2026-12-04/candle_check_report.txt

Part 1 -- archive accuracy: every whole minute m = 1..14 of every recorded window, the candle's
  bid/ask against the recorded quote at the same second; also at -60/-1/+1/+60 s, to catch a
  candle stamped one minute off.
  Fixed before looking: the archive is USABLE if the best-agreeing lag is 0 or +-1 s (a candle
  stamped a second early or late changes nothing for a rule that buys at a whole minute), and at
  that lag >= 90% of minute quotes agree to the cent on both bid and ask, with mean ask gap < 1c.
Part 2 -- FAV90 at 10 min left (the one surviving candidate) on the recorded windows: the bet
  chosen from the recording vs from the candle, contracts available at that price, and the price
  1 s and 5 s later (how much a slow order would lose). Information only: ~5 days is too few bets
  to judge the rule itself.

  python3 candle_check.py            # normal run
  python3 candle_check.py --selftest # builds fake candles from the recording; must report 100%
"""
import argparse, glob, json, math, os
from collections import defaultdict
import numpy as np

W = os.path.expanduser('~/work'); REPO = os.path.expanduser('~/mnt/KalshiBTCTrader')
P2 = 1795910400                        # 2026-11-29 00:00 UTC, first recorded day
LAGS = (0, -1, 1, -60, 60)
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 9)) / 100 / 10


def load_rec(ext):
    tk, res, close = defaultdict(list), {}, {}
    for d in sorted(glob.glob(os.path.join(ext, '*', ''))):
        f = d + 'tick.csv'
        if os.path.exists(f):
            for ln in open(f):
                p = ln.rstrip('\n').split(',')
                try: tk[p[0]].append((int(p[1]), float(p[3]), float(p[4]), float(p[5]), float(p[6])))
                except (ValueError, IndexError): pass
        f = d + 'life.csv'
        if os.path.exists(f):
            for ln in open(f):
                try: e = json.loads(ln)
                except ValueError: continue
                if e.get('event_type') == 'determined' and e.get('result') in ('yes', 'no'):
                    ts = int(e['determination_ts']); ts -= ts % 900   # determination can come seconds after the close; markets close on 15-min marks
                    res[e['market_ticker']] = e['result'] == 'yes'; close[e['market_ticker']] = ts
    rec = {}
    for t, rows in tk.items():
        rows.sort(); rec[t] = np.array(rows)
    return rec, res, close


def quote_at(rec, t, s):
    """last recorded (bid, ask, bid_size, ask_size) at or before second s; None if older than 30 s"""
    a = rec.get(t)
    if a is None: return None
    k = np.searchsorted(a[:, 0], s * 1000, side='right') - 1
    if k < 0 or s * 1000 - a[k, 0] > 30000: return None
    return a[k, 1:]


def fav(b, k, maxsp=0.05):   # identical to rerun_all.py fav(.90, 1.0)
    if b is None or k is None or not (k - b <= maxsp + 1e-9): return None
    if 0 < k < 1 and .90 <= k < 1: return ('Y', k)
    if 0 < b < 1 and .90 <= 1 - b < 1: return ('N', 1 - b)
    return None


def run(bf, ext, out):
    rec, res, close = load_rec(ext)
    ca = {}
    for ln in open(bf):
        if ln.startswith('{"k": "candles|'):
            r = json.loads(ln); k = r['k'].split('|')
            if int(k[3]) >= P2 and k[1] in rec: ca[k[1]] = (int(k[3]), r['v'])
        elif ln.startswith('{"k": "markets|'):
            for m in json.loads(ln)['v']:
                if m.get('result') in ('yes', 'no'): res.setdefault(m['ticker'], m['result'] == 'yes')
    L = []
    L.append(f'recorded windows {len(close)}; with archived candles {len(ca)}')
    if not ca:
        L.append('no candles for the recorded days -- run backfill.py --recorded on the Mac first')
        return finish(L, out)

    # ---------------- part 1: archive vs recording
    st = {g: {lag: [0, 0, 0, 0, [], []] for lag in LAGS} for g in ('all', 'm5', 'fav')}
    nmin = nnull = 0
    for t, (end, cs) in ca.items():
        T0 = end - 900
        for c in cs:
            if c[0] is None or (c[0] - T0) % 60: continue
            m = (c[0] - T0) // 60
            if not 1 <= m <= 14: continue
            nmin += 1
            if c[1] is None or c[2] is None: nnull += 1; continue
            cb, ck = float(c[1]), float(c[2])
            q0 = quote_at(rec, t, c[0])
            groups = ['all'] + (['m5'] if m == 5 else []) + (['fav'] if q0 is not None and (q0[1] >= .9 or q0[0] <= .1) else [])
            for lag in LAGS:
                q = quote_at(rec, t, c[0] + lag)
                if q is None: continue
                eb, ek = abs(cb - q[0]) < .005, abs(ck - q[1]) < .005
                for g in groups:
                    s = st[g][lag]; s[0] += 1; s[1] += eb and ek; s[2] += eb; s[3] += ek
                    s[4].append(abs(ck - q[1])); s[5].append(abs(cb - q[0]))
    L.append(f'\nPART 1 -- candle quote vs our recording ({nmin} candle minutes; {nnull} with no bid/ask in the candle)')
    names = {'all': 'all minutes', 'm5': 'minute 5 only (10 min left, where FAV90 buys)', 'fav': 'minutes where one side was >= 90c'}
    for g in st:
        L.append(f'  {names[g]}:')
        for lag in LAGS:
            s = st[g][lag]
            if not s[0]: continue
            L.append(f'    recording at {lag:+3d} s: n {s[0]:6d}  bid+ask same {100 * s[1] / s[0]:5.1f}%  bid {100 * s[2] / s[0]:5.1f}%  ask {100 * s[3] / s[0]:5.1f}%'
                     f'  mean gap ask {100 * np.mean(s[4]):.2f}c bid {100 * np.mean(s[5]):.2f}c  ask within 1c {100 * np.mean(np.array(s[4]) < .015):5.1f}%')
    a0 = st['all'][0]
    if a0[0]:
        best = max(LAGS, key=lambda lag: st['all'][lag][1] / max(st['all'][lag][0], 1))
        sb = st['all'][best]
        ok = abs(best) <= 1 and sb[1] / sb[0] >= .90 and np.mean(sb[4]) < .01
        L.append(f'  VERDICT: archive {"USABLE" if ok else "NOT RELIABLE"} (rule: best lag 0 or +-1 s, >=90% same there, mean ask gap < 1c; best lag here {best:+d} s, {100 * sb[1] / sb[0]:.1f}% same)')

    # ---------------- part 2: FAV90 at 10 min left on the recorded windows
    B = []
    for t, cl_ in close.items():
        if cl_ < P2 or t not in res: continue
        s0 = cl_ - 600
        q = quote_at(rec, t, s0)
        br = fav(q[0], q[1]) if q is not None else None
        bc = None
        if t in ca:
            for c in ca[t][1]:
                if c[0] == s0 and c[1] is not None and c[2] is not None: bc = fav(float(c[1]), float(c[2]))
        if not (br or bc): continue
        r = dict(t=t, rec=br, cand=bc, y=res[t])
        if br:
            side, px = br; r['size'] = q[3] if side == 'Y' else q[2]
            for dt in (1, 5):
                q2 = quote_at(rec, t, s0 + dt)
                r[f'p{dt}'] = None if q2 is None else (q2[1] if side == 'Y' else 1 - q2[0])
        B.append(r)
    pnl = lambda side, px, y: (1.0 if (y if side == 'Y' else not y) else 0.0) - px - fee10(px)
    R = [b for b in B if b['rec']]; C = [b for b in B if b['cand']]
    L.append(f'\nPART 2 -- FAV90 at 10 min left on the recorded days (information only; too few bets to judge the rule)')
    if R:
        pr = [pnl(*b['rec'], b['y']) for b in R]
        L.append(f'  priced from our recording: {len(R)} bets, {100 * np.mean(pr):+.2f}c/contract after fee, won {sum(p > 0 for p in pr)}/{len(R)}')
    if C:
        pc = [pnl(*b['cand'], b['y']) for b in C]
        L.append(f'  priced from the archive  : {len(C)} bets, {100 * np.mean(pc):+.2f}c/contract after fee, won {sum(p > 0 for p in pc)}/{len(C)}')
    same = [b for b in B if b['rec'] and b['cand'] and b['rec'][0] == b['cand'][0]]
    L.append(f'  same bet in both: {len(same)}; only in recording: {sum(1 for b in B if b["rec"] and not b["cand"])}; only in archive: {sum(1 for b in B if b["cand"] and not b["rec"])}'
             + (f'; mean price gap on the same bets {100 * np.mean([abs(b["rec"][1] - b["cand"][1]) for b in same]):.2f}c' if same else ''))
    if R:
        sz = np.array([b['size'] for b in R])
        L.append(f'  contracts offered at the bet price: median {np.median(sz):.0f}, smallest 10% below {np.percentile(sz, 10):.0f}; >=100 in {100 * np.mean(sz >= 100):.0f}%, >=1000 in {100 * np.mean(sz >= 1000):.0f}% of bets')
        for dt in (1, 5):
            d = np.array([b[f'p{dt}'] - b['rec'][1] for b in R if b.get(f'p{dt}') is not None])
            if len(d):
                L.append(f'  price {dt} s later: same or cheaper in {100 * np.mean(d <= 1e-9):.0f}% of bets, average move {100 * d.mean():+.2f}c (a slow order pays this)')
    return finish(L, out)


def finish(L, out):
    txt = '\n'.join(L) + '\n'; print(txt)
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True); open(out, 'w').write(txt); print('written', out)


def selftest(ext):
    """fake an archive from the recording itself: lag 0 must show 100% and the two FAV90 pricings must agree"""
    import tempfile
    rec, res, close = load_rec(ext)
    p = os.path.join(tempfile.mkdtemp(), 'bf.jsonl')
    with open(p, 'w') as f:
        for t, cl_ in close.items():
            if t not in rec: continue
            v = []
            for m in range(1, 15):
                q = quote_at(rec, t, cl_ - 900 + 60 * m)
                if q is not None: v.append([cl_ - 900 + 60 * m, float(q[0]), float(q[1]), None, None])
            f.write(json.dumps({'k': f'candles|{t}|{cl_ - 900}|{cl_}|1', 'v': v}) + '\n')
    run(p, ext, None)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--bf', default=f'{REPO}/data/derived/backfill/backfill.jsonl')
    ap.add_argument('--ext', default=f'{W}/ext')
    ap.add_argument('--out', default=f'{REPO}/docs/research/candle_check_2026-12-04/candle_check_report.txt')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    selftest(a.ext) if a.selftest else run(a.bf, a.ext, a.out)
