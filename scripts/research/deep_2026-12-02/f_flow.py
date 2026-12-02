"""F. Does recent order flow or top-of-book size imbalance predict the next Kalshi mid move enough to pay a taker?
Grid 250 ms, tau 120-900 s, two-sided books. Reports the average next-1s / next-5s mid change by signal decile."""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
def step(tq, ts, vs):
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
F, I, M1, M5, MK = [], [], [], [], []
for mi, t in enumerate(mlist):
    m = META[t]; d = load(t); top = d['top']; tr = d['trade']
    o = np.argsort(top[:,1], kind='stable'); top = top[o]
    ok = (top[:,2] >= 0) & (top[:,4] >= 0); trc = top[ok,1]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    imb = (top[ok,3] - top[ok,5]) / np.maximum(top[ok,3] + top[ok,5], 1)
    g = np.arange(m['close'] - 900000, m['close'] - 125000, 250)
    md = step(g, trc, mid); md1 = step(g + 1000, trc, mid); md5 = step(g + 5000, trc, mid); im = step(g, trc, imb)
    tr = tr[np.argsort(tr[:,1], kind='stable')]
    sv = np.where(tr[:,4] == 1, tr[:,3], -tr[:,3]); cs = np.concatenate([[0], np.cumsum(sv)])
    a = np.searchsorted(tr[:,1], g - 1000, side='right'); b = np.searchsorted(tr[:,1], g, side='right')
    flow = cs[b] - cs[a]
    k = ~np.isnan(md) & ~np.isnan(md1) & ~np.isnan(md5) & ~np.isnan(im) & (md > .1) & (md < .9)
    F.append(flow[k]); I.append(im[k]); M1.append((md1-md)[k]); M5.append((md5-md)[k]); MK.append(np.full(k.sum(), mi))
F, I, M1, M5 = map(np.concatenate, (F, I, M1, M5))
for name, s in (('signed taker flow, last 1 s (contracts)', F), ('top-of-book size imbalance (bid-ask)/(bid+ask)', I)):
    print(name, ' n', len(s), ' corr next1s', np.corrcoef(s, M1)[0,1].round(3), ' corr next5s', np.corrcoef(s, M5)[0,1].round(3))
    q = np.quantile(s, np.linspace(0, 1, 11))
    for j in (0, 1, 8, 9):
        k = (s >= q[j]) & (s <= q[j+1])
        print(f'   decile {j+1:>2}: signal {q[j]:>10.2f}..{q[j+1]:<10.2f} next1s {100*M1[k].mean():+.3f}c  next5s {100*M5[k].mean():+.3f}c')
print('taker round-trip cost near 50c: ~1c spread + 2 x 1.75c fees = ~4.5c (or ~2.25c one-way if held to settlement)')
