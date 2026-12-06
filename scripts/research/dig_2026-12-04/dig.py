#!/usr/bin/env python3
"""Edge search on the full KXBTC15M history, run exactly as docs/research/dig_2026-12-04/PLAN.md (fixed first).
Reads ~/work/dig_base.npz (rerun_all.py with DUMP=1). Writes docs/research/dig_2026-12-04/dig_report.txt."""
import math, os, datetime as dt
from collections import defaultdict
from zoneinfo import ZoneInfo
import numpy as np
W = os.path.expanduser('~/work'); REPO = os.path.expanduser('~/mnt/KalshiBTCTrader'); ET = ZoneInfo('America/New_York')
z = np.load(f'{W}/dig_base.npz', allow_pickle=True)
Q, cl, Y, Sm, Vm = z['Q'], z['cl'], z['Y'], z['Sm'], z['Vm']; N = len(cl)
SPLIT, STOP, PEN = 1780272000000, 1798761600000, 0.003      # 2026-06-01 UTC; 2027-01-01 UTC; +0.3c
assert cl.max() < STOP
disc = cl < SPLIT; conf = cl >= SPLIT
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 9)) / 100 / 10
day = cl // 86400000
B, K = Q[:, :, 0], Q[:, :, 1]
ya = np.where((K > 0) & (K < 1), K, np.nan); na = np.where((B > 0) & (B < 1), 1 - B, np.nan)
okspread = (K - B) <= 0.05 + 1e-9
mid = (B + K) / 2

def score(bets, mask, pen):
    b = [x for x in bets if mask[x[0]]]
    if len(b) < 2: return dict(n=len(b))
    px = np.array([x[2] for x in b]) + pen; win = np.array([Y[i] if s == 'Y' else 1 - Y[i] for i, s, _ in b])
    pnl = win - px - np.array([fee10(p) for p in px]); g = defaultdict(lambda: [0.0, 0])
    for v, i in zip(pnl, [x[0] for x in b]): g[day[i]][0] += v; g[day[i]][1] += 1
    S = np.array([a for a, _ in g.values()]); n_ = np.array([c for _, c in g.values()]); mu = pnl.mean(); D = len(S)
    se = math.sqrt(D / max(D - 1, 1) * ((S - mu * n_) ** 2).sum()) / len(pnl)
    return dict(n=len(b), px=float(px.mean() - pen), won=float(win.mean()), c=100 * mu, t=mu / se if se > 0 else float('nan'))

V = []   # (family, name, bets)
def first(cond_side):
    out = []
    for i in range(N):
        r = cond_side(i)
        if r: out.append((i, *r))
    return out
# 1. favourite surface
for lo, hi, lab in ((0.90, 0.94, '90-94'), (0.94, 0.97, '94-97'), (0.97, 0.9995, '97-99.9')):
    for m in range(1, 15):
        cy = okspread[:, m] & (ya[:, m] >= lo) & (ya[:, m] < hi); cn = okspread[:, m] & ~cy & (na[:, m] >= lo) & (na[:, m] < hi)
        bets = [(i, 'Y', ya[i, m]) for i in np.flatnonzero(cy)] + [(i, 'N', na[i, m]) for i in np.flatnonzero(cn)]
        V.append(('1 favourite', f'{lab}c side at {15 - m:2d} min left', bets))
# 2 and 3. Kalshi overreaction (3: BTC did not move)
def over(D, follow, quiet):
    def f(i):
        for m in range(2, 14):
            if not (okspread[i, m] and okspread[i, m - 1]): continue
            d = mid[i, m] - mid[i, m - 1]
            if not (abs(d) >= D - 1e-9): continue
            if quiet:
                if not (np.isfinite(Sm[i, m]) and np.isfinite(Sm[i, m - 1]) and np.isfinite(Vm[i, m])): continue
                if abs(Sm[i, m] - Sm[i, m - 1]) >= 0.5 * Vm[i, m] * math.sqrt(60): continue
            buy_yes = (d > 0) == follow
            px = ya[i, m] if buy_yes else na[i, m]
            if px == px: return ('Y' if buy_yes else 'N', px)
        return None
    return f
for D in (0.10, 0.20, 0.30):
    for fol in (False, True):
        V.append(('2 Kalshi jump', f"{'follow' if fol else 'fade'} a >= {int(D * 100)}c one-minute move", first(over(D, fol, False))))
for D in (0.10, 0.20):
    for fol in (False, True):
        V.append(('3 jump, BTC quiet', f"{'follow' if fol else 'fade'} a >= {int(D * 100)}c move, BTC flat", first(over(D, fol, True))))
# 4. favourites at 10 min left by time
m = 5; cy = okspread[:, m] & (ya[:, m] >= 0.90) & (ya[:, m] < 1); cn = okspread[:, m] & ~cy & (na[:, m] >= 0.90) & (na[:, m] < 1)
fav = [(i, 'Y', ya[i, m]) for i in np.flatnonzero(cy)] + [(i, 'N', na[i, m]) for i in np.flatnonzero(cn)]
when = {i: dt.datetime.fromtimestamp((cl[i] - 600000) / 1000, ET) for i, _, _ in fav}
for a, b_ in ((0, 6), (6, 12), (12, 18), (18, 24)):
    V.append(('4 fav by time', f'90c+ at 10 min, {a:02d}-{b_:02d} ET', [x for x in fav if a <= when[x[0]].hour < b_]))
V.append(('4 fav by time', '90c+ at 10 min, weekend', [x for x in fav if when[x[0]].weekday() >= 5]))
V.append(('4 fav by time', '90c+ at 10 min, weekday', [x for x in fav if when[x[0]].weekday() < 5]))
assert len(V) == 58, len(V)

L = [f'dig.py run {dt.datetime.utcnow().isoformat()[:19]}Z; plan docs/research/dig_2026-12-04/PLAN.md; windows {N}: discovery {int(disc.sum())} (to 2026-05-31), confirmation {int(conf.sum())} (2026-06-01 -> 12-03)',
     'c = profit per contract after fee; c+0.3 = after fee with every price +0.3c (decision basis); t on c+0.3, clustered by day', '',
     'DISCOVERY (Dec 10 2025 -> May 31 2026), all 58 variants; * = selected (n >= 150, c+0.3 > 0, t >= 2.58)',
     f"  {'family':<18}{'variant':<38}{'bets':>6}{'price':>7}{'won':>7}{'c':>7}{'c+0.3':>7}{'t':>7}"]
sel = []
for fam, nm, bets in V:
    a = score(bets, disc, 0.0); b = score(bets, disc, PEN)
    if b.get('n', 0) < 2: L.append(f'  {fam:<18}{nm:<38}{b.get("n", 0):>6}'); continue
    s = b['n'] >= 150 and b['c'] > 0 and b['t'] >= 2.58
    if s: sel.append((fam, nm, bets))
    L.append(f"{'*' if s else ' '} {fam:<18}{nm:<38}{b['n']:>6}{b['px']:7.3f}{b['won']:7.3f}{a['c']:+7.2f}{b['c']:+7.2f}{b['t']:+7.2f}")
L += ['', f'SELECTED: {len(sel)} of 58 (about 0.3 expected by chance)', '',
      'CONFIRMATION (Jun 1 -> Dec 3 2026), selected variants only; PASS = c+0.3 > 0 and t >= 2.0']
for fam, nm, bets in sel:
    a = score(bets, conf, 0.0); b = score(bets, conf, PEN)
    L.append(f"  {fam:<18}{nm:<38}{b['n']:>6}{b['px']:7.3f}{b['won']:7.3f}{a['c']:+7.2f}{b['c']:+7.2f}{b['t']:+7.2f}  -> {'PASS' if b['c'] > 0 and b['t'] >= 2.0 else 'FAIL'}")
if not sel: L.append('  (nothing selected, nothing to confirm)')
L += ['', 'FOR THE RECORD ONLY (decided after the verdict above, not used for any decision): confirmation months, all variants']
for fam, nm, bets in V:
    b = score(bets, conf, PEN)
    if b.get('n', 0) >= 2: L.append(f"  {fam:<18}{nm:<38}{b['n']:>6}{b['px']:7.3f}{b['won']:7.3f}{b['c']:+7.2f}{b['t']:+7.2f}")
txt = '\n'.join(L) + '\n'; print(txt)
open(f'{REPO}/docs/research/dig_2026-12-04/dig_report.txt', 'w').write(txt)
