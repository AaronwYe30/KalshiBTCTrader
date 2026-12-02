"""D. Who moves first? Cross-correlation on a 100 ms grid (by local receive time) of
 (1) Kalshi book mid vs Model 0 fair value (from BRTI 5 Hz), all recorded markets, tau 120-900 s, two-sided books;
 (2) Coinbase mid vs BRTI 5 Hz (Dec 1 13:17 UTC onward)."""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
G = 100; LAGS = range(-30, 31)
def step(tq, ts, vs):  # value of step function (ts sorted) at tq
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
num = {l: 0.0 for l in LAGS}; den1 = den2 = 0.0; cnt = 0
acc = {l: [] for l in LAGS}
for mi, t in enumerate(mlist):
    m = META[t]; s = D['mi'] == mi
    r = D['r'][s]; p = D['p'][s]; tau = D['tau'][s]
    top = load(t)['top']; o = np.argsort(top[:,1], kind='stable'); top = top[o]
    ok = (top[:,2] >= 0) & (top[:,4] >= 0)
    tr = top[ok,1]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    g = np.arange(m['close'] - 900000, m['close'] - 120000, G)
    pm = step(g, r, p); km = step(g, tr, mid)
    dp = np.diff(pm); dk = np.diff(km)
    for l in LAGS:   # corr( dk[t], dp[t+l] ): l>0 means Kalshi move precedes BRTI-model move
        if l >= 0: a, b = dk[:len(dk)-l], dp[l:]
        else: a, b = dk[-l:], dp[:len(dp)+l]
        k = ~np.isnan(a) & ~np.isnan(b); acc[l].append((np.sum(a[k]*b[k]), np.sum(a[k]**2), np.sum(b[k]**2)))
print('(1) corr( Kalshi mid change at t , Model0 fair-value change at t+lag ), 100 ms steps; lag>0: Kalshi first')
res = {}
for l in LAGS:
    x = np.array(acc[l]); res[l] = x[:,0].sum()/np.sqrt(x[:,1].sum()*x[:,2].sum())
for l in LAGS:
    if l % 2 == 0 or abs(l) <= 5: print(f'  lag {l*G/1000:+5.1f}s  corr {res[l]:+.4f}')
print('  sum of corr, Kalshi-first lags (+0.1..+3s):', round(sum(res[l] for l in LAGS if l > 0), 3), ' BRTI-first lags:', round(sum(res[l] for l in LAGS if l < 0), 3), ' same step:', round(res[0],3))
# (2) Coinbase vs BRTI
S = np.loadtxt('spot.csv', delimiter=','); S = S[np.argsort(S[:,4], kind='stable')]
cr = S[:,4].astype(np.int64); cm = (S[:,2] + S[:,3]) / 2
g = np.arange(cr[0] + 1000, cr[-1] - 1000, G)
bm = step(g, B5R, B5V); cmg = step(g, cr, cm)
db = np.diff(bm); dc = np.diff(cmg)
print('\n(2) corr( Coinbase mid change at t , BRTI change at t+lag ), 100 ms steps; lag>0: Coinbase first;', f'{len(g)*G/3.6e6:.1f} h')
out = {}
for l in LAGS:
    if l >= 0: a, b = dc[:len(dc)-l], db[l:]
    else: a, b = dc[-l:], db[:len(db)+l]
    k = ~np.isnan(a) & ~np.isnan(b); out[l] = np.corrcoef(a[k], b[k])[0,1]
for l in LAGS:
    if l % 2 == 0 or abs(l) <= 5: print(f'  lag {l*G/1000:+5.1f}s  corr {out[l]:+.4f}')
print('  sum Coinbase-first:', round(sum(out[l] for l in LAGS if l > 0),3), ' BRTI-first:', round(sum(out[l] for l in LAGS if l < 0),3), ' same:', round(out[0],3))
