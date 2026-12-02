"""Test two variations of the first-90 s trend idea on recorded KXBTC15M windows (exploratory).
A. Taker: at 1:30 (+latency) buy the trend side or the opposite side at the ask; taker fee; hold to settlement.
B. Maker: at 1:30 rest a 1-contract bid joining the best bid on the trend or opposite side; fill from later trades.
   'touch'  = filled when any taker sells into our price (optimistic, ignores queue).
   'queue'  = filled only after the size ahead of us at 1:30 has traded at our price, or the price trades through us.
   'queue/2'= as queue, but assume half of the size ahead cancels (a middle case).
   Maker fee 0 (KXBTC15M appears to be taker-fee only, VERIFIED_FACTS 7.2); 0.0175 multiplier shown as a check."""
import json, math, glob, collections
from bisect import bisect_right
mk = json.load(open('markets.json'))
px = {}
for ln in open('rec_brti1.csv'):
    t, v = ln.split(','); t = int(t)
    if t % 1000 == 0: px[t] = float(v)
Q = collections.defaultdict(list); TR = collections.defaultdict(list)
for f in glob.glob('ex/*_ticker.csv'):
    for ln in open(f):
        t, ts, b, a, bs, as_ = ln.rstrip().split(','); Q[t].append((int(ts), float(b), float(a), float(bs), float(as_)))
for f in glob.glob('ex/*_trade.csv'):
    for ln in open(f):
        t, ts, p, c, ty = ln.rstrip().split(','); TR[t].append((int(ts), round(float(p), 4), float(c), ty == '1'))
for t in Q: Q[t].sort()
for t in TR: TR[t].sort()
W = []
for t, m in mk.items():
    if m.get('result') not in ('yes','no') or t not in Q: continue
    o = m['open']; p0, p90 = px.get(o), px.get(o + 90000)
    if p0 is None or p90 is None or p90 == p0: continue
    W.append(dict(t=t, o=o, c=m['close'], up=p90 > p0, mv=abs(p90 - p0), yes=m['result'] == 'yes'))
print('windows with BRTI at 0/90 s and quotes near 1:30:', len(W), '| trades loaded:', sum(len(v) for v in TR.values()))
def quote(w, L):
    q = Q[w['t']]; i = bisect_right([x[0] for x in q], w['o'] + 90000 + L) - 1
    return q[i] if i >= 0 else None
def stat(pl):
    n = len(pl)
    if n < 2: return f'n={n}'
    mu = sum(pl)/n; se = math.sqrt(sum((x-mu)**2 for x in pl)/(n-1)/n)
    return f'n={n:3d}  P&L {100*mu:+6.2f}c (SE {100*se:4.2f}, t={mu/se if se else 0:+.2f})'
print('\n=== A. TAKER at 1:30, buy at the ask, taker fee, held to settlement ===')
for side in ('follow', 'fade'):
    for L in (0, 250, 1000):
        for lo, lab in ((0, 'all'), (50, 'move>=$50'), (100, 'move>=$100')):
            pl = []; wins = []; pr = []
            for w in W:
                if w['mv'] < lo: continue
                q = quote(w, L)
                if not q: continue
                _, b, a, _, _ = q
                buy_yes = w['up'] if side == 'follow' else not w['up']
                P = a if buy_yes else 1 - b
                if not (0 < P < 1): continue
                win = w['yes'] if buy_yes else not w['yes']
                pl.append((1 if win else 0) - P - 0.07*P*(1-P)); wins.append(win); pr.append(P)
            print(f'  {side:6s} L={L:4d}ms {lab:10s} right {100*sum(wins)/len(wins):5.1f}%  paid {100*sum(pr)/len(pr):5.1f}c  {stat(pl)}')
print('\n=== B. MAKER: 1-contract bid joining the best bid at 1:30 on that side ===')
def maker(w, side, rule, D):
    q = quote(w, 0)
    if not q: return None
    _, b, a, bs, as_ = q
    buy_yes = w['up'] if side == 'follow' else not w['up']
    # our resting price in YES terms: YES bid at b, or NO bid at 1-a (i.e. we sell YES at a)
    price = b if buy_yes else 1 - a
    ahead = (bs if buy_yes else as_) * (0.5 if rule == 'queue/2' else 1)
    if not (0 < price < 1): return None
    end = min(w['o'] + 90000 + D, w['c'])
    done = 0.0
    for ts, yp, cnt, taker_yes in TR.get(w['t'], ()):
        if ts <= w['o'] + 90000: continue
        if ts > end: break
        if buy_yes:   # we are filled by takers selling YES (taker bought NO) at yes_price <= b
            if taker_yes: continue
            hit, through = yp <= b + 1e-9, yp < b - 1e-9
        else:         # we hold a NO bid at 1-a; filled by takers buying YES at yes_price >= a
            if not taker_yes: continue
            hit, through = yp >= a - 1e-9, yp > a + 1e-9
        if not hit: continue
        if rule == 'touch' or through: return (buy_yes, price)
        done += cnt
        if done > ahead: return (buy_yes, price)
    return 'nofill'
for side in ('follow', 'fade'):
    for D, dl in ((60000, '60 s'), (300000, '5 min'), (750000, 'to 1 min left')):
        for rule in ('touch', 'queue/2', 'queue'):
            pl = []; plf = []; wins = []; n = 0; uncond = []
            for w in W:
                r = maker(w, side, rule, D)
                if r is None: continue
                n += 1
                buy_yes = w['up'] if side == 'follow' else not w['up']
                uncond.append(w['yes'] if buy_yes else not w['yes'])
                if r == 'nofill': continue
                _, P = r; win = w['yes'] if buy_yes else not w['yes']
                pl.append((1 if win else 0) - P); plf.append((1 if win else 0) - P - 0.0175*P*(1-P)); wins.append(win)
            fr = len(pl)/n if n else 0
            wr = f'{100*sum(wins)/len(wins):5.1f}%' if wins else '  n/a'
            print(f'  {side:6s} {dl:14s} {rule:8s} filled {100*fr:5.1f}%  right when filled {wr} (all windows {100*sum(uncond)/len(uncond):5.1f}%)  {stat(pl)}  | with maker fee {100*sum(plf)/max(len(plf),1):+6.2f}c')
