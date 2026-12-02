"""C2. Taker strategies on recorded books with latency: first qualifying moment per market and side,
IOC at the decision price; fill at the book seen L ms later (if not worse). P&L to settlement after taker fee."""
from lib import *
D = {k: v for k, v in np.load('decisions.npz').items()}
mi = D['mi'].astype(int); tau = D['tau']; p = D['p']; y = D['y']
nM = mi.max() + 1; rng = np.random.default_rng(11)
VARIANTS = []
def run(label, cand_yes, cand_no, L):
    """cand_*: boolean masks over decisions. Takes the first candidate per market (YES or NO, whichever first)."""
    res = []
    for side, cand in (('yes', cand_yes), ('no', cand_no)):
        idx = np.flatnonzero(cand)
        if len(idx) == 0: continue
        first = {}
        for i in idx:
            first.setdefault(mi[i], i)
        for m_, i in first.items():
            if side == 'yes':
                px0, pxL = D['ask0'][i], D[f'ask{L}'][i]; win = y[i]
            else:
                px0, pxL = 1 - D['bid0'][i], 1 - D[f'bid{L}'][i]; win = 1 - y[i]
            res.append((m_, D['r'][i], side, px0, pxL, win))
    # one trade per market: earliest
    best = {}
    for r_ in res:
        if r_[0] not in best or r_[1] < best[r_[0]][1]: best[r_[0]] = r_
    pnl = []; nofill = 0
    for m_, _, side, px0, pxL, win in best.values():
        if pxL > px0 + 1e-9 or pxL > 1: nofill += 1; continue
        pnl.append(win - pxL - fee(pxL))
    pnl = np.array(pnl); n = len(pnl)
    if n < 10:
        print(f'{label:<52} trades {n:>3} (too few)'); return
    se = pnl.std(ddof=1)/np.sqrt(n); bs = [pnl[rng.integers(0,n,n)].mean() for _ in range(2000)]
    lo, hi = np.percentile(bs, [0.5, 99.5]); VARIANTS.append((label, pnl.mean(), lo, hi))
    flag = '  <-- 99% CI > 0' if lo > 0 else ('  (99% CI < 0)' if hi < 0 else '')
    print(f'{label:<52} trades {n:>3} nofill {nofill:>3} win {np.mean(pnl > 0):.3f} mean {pnl.mean()*100:+6.2f}c [{lo*100:+6.2f},{hi*100:+6.2f}]{flag}')
two_yes = D['ask0'] <= 1; two_no = D['bid0'] >= 0
evy = p - D['ask0'] - fee(np.clip(D['ask0'],0,1)); evn = (1-p) - (1-D['bid0']) - fee(np.clip(1-D['bid0'],0,1))
print('S1 speed gap: Model 0 (BRTI 5Hz as received) vs executable price')
for lo_, hi_ in [(300,900),(120,300),(60,120),(30,60),(0,30)]:
    w = (tau >= lo_) & (tau < hi_)
    for th in (0.01, 0.02, 0.04):
        for L in (0, 50, 250):
            run(f'  tau {lo_}-{hi_} EV>{th:.2f} L={L}ms', w & two_yes & (evy > th), w & two_no & (evn > th), L)
print('\nS2 favourites: buy the side whose ask enters a price band (first time per market), L=50ms')
askn = 1 - D['bid0']
for lo_, hi_ in [(60,120),(30,60),(0,30)]:
    w = (tau >= lo_) & (tau < hi_)
    for b0, b1 in [(.80,.90),(.90,.95),(.95,.98),(.98,.995)]:
        run(f'  tau {lo_}-{hi_} ask {b0:.3f}-{b1:.3f}', w & two_yes & (D['ask0'] >= b0) & (D['ask0'] < b1),
            w & two_no & (askn >= b0) & (askn < b1), 50)
print('\nS3 favourites the model also backs (model prob of side >= ask + 2c), L=50ms')
for lo_, hi_ in [(60,120),(30,60),(0,30)]:
    w = (tau >= lo_) & (tau < hi_)
    run(f'  tau {lo_}-{hi_} ask 0.80-0.98, model>=ask+0.02', w & two_yes & (D['ask0'] >= .8) & (D['ask0'] < .98) & (p >= D['ask0'] + .02),
        w & two_no & (askn >= .8) & (askn < .98) & ((1-p) >= askn + .02), 50)
n = len(VARIANTS); pos = sum(1 for v in VARIANTS if v[2] > 0); neg = sum(1 for v in VARIANTS if v[3] < 0)
print(f'\nvariants evaluated {n}; 99% CI above 0: {pos}; below 0: {neg}; expected above 0 by chance ~{n*0.005:.1f}')
