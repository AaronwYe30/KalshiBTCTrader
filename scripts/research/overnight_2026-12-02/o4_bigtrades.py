"""O4. Do large taker trades push the Kalshi price too far (overshoot that reverts)? Event study, tau 120-900 s, two-sided books.
Big trade = top 0.5% by contracts within the recorded set. Measure the mid change in the trade's direction from just before
the trade to +1 s / +5 s / +30 s / +60 s, minus the change in Model 0 fair value (from BRTI) over the same span.
A reversal larger than the ~1c spread would suggest posting orders against big prints."""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
def step(tq, ts, vs):
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
allsizes = []
for t in mlist:
    tr = load(t)['trade']; allsizes.append(tr[:,3])
cut = np.quantile(np.concatenate(allsizes), 0.995); print(f'big trade = at least {cut:,.0f} contracts (top 0.5%)')
OFF = [-1000, 0, 1000, 5000, 30000, 60000]; acc = []; accfv = []
for mi, t in enumerate(mlist):
    m = META[t]; d = load(t); tr = d['trade']; top = d['top']
    top = top[np.argsort(top[:,0], kind='stable')]; ok = (top[:,2] >= 0) & (top[:,4] >= 0)
    ts_b = top[ok,0]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    s = D['mi'] == mi; rr = D['r'][s]; pp = D['p'][s]          # model by local receive time; trade ts is exchange time (~3 ms apart)
    big = tr[(tr[:,3] >= cut) & (tr[:,0] < m['close'] - 120000) & (tr[:,0] > m['close'] - 900000)]
    last = -1e18
    for ts, rv, yp, cnt, ty in big:
        if ts - last < 5000: continue                         # one event per 5 s
        last = ts; sg = 1 if ty == 1 else -1                   # taker bought YES -> price pushed up
        mids = step(np.array([ts + o for o in OFF]) - 1, ts_b, mid) if False else step(np.array([ts - 1 if o == 0 else ts + o for o in OFF]), ts_b, mid)
        fv = step(np.array([ts - 1 if o == 0 else ts + o for o in OFF]), rr, pp)
        if np.isnan(mids).any() or np.isnan(fv).any(): continue
        acc.append(sg * (mids - mids[1])); accfv.append(sg * (fv - fv[1]))
A = np.array(acc); FV = np.array(accfv)
print('events', len(A))
for j, o in enumerate(OFF):
    if o <= 0: continue
    ex = A[:, j] - FV[:, j]
    print(f'  +{o/1000:>4.0f}s  mid move {100*A[:,j].mean():+.2f}c  fair-value move {100*FV[:,j].mean():+.2f}c  excess {100*ex.mean():+.2f}c (SE {100*ex.std(ddof=1)/np.sqrt(len(ex)):.2f})')
print('  reading: a positive excess that shrinks later = overshoot that reverts; a stable excess = the big trader knew something')
