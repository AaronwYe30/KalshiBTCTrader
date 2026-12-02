"""D2. Coinbase (our feed) vs Kalshi book mid: who moves first? 100 ms grid, markets closing after spot start."""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
S = np.loadtxt('spot.csv', delimiter=','); S = S[np.argsort(S[:,4], kind='stable')]
cr = S[:,4].astype(np.int64); cm = (S[:,2] + S[:,3]) / 2
def step(tq, ts, vs):
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
G = 100; LAGS = range(-20, 21); acc = {l: [] for l in LAGS}; nm = 0
for mi, t in enumerate(mlist):
    m = META[t]
    if m['open'] < cr[0] + 60000: continue
    nm += 1
    top = load(t)['top']; o = np.argsort(top[:,1], kind='stable'); top = top[o]
    ok = (top[:,2] >= 0) & (top[:,4] >= 0); tr = top[ok,1]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    g = np.arange(m['close'] - 900000, m['close'] - 120000, G)
    dk = np.diff(step(g, tr, mid)); dc = np.diff(step(g, cr, cm))
    for l in LAGS:   # corr( dc[t], dk[t+l] ): l>0 means Coinbase first
        if l >= 0: a, b = dc[:len(dc)-l], dk[l:]
        else: a, b = dc[-l:], dk[:len(dk)+l]
        k = ~np.isnan(a) & ~np.isnan(b); acc[l].append((np.sum(a[k]*b[k]), np.sum(a[k]**2), np.sum(b[k]**2)))
print('markets', nm, ' corr( Coinbase mid change at t , Kalshi mid change at t+lag ); lag>0: Coinbase first')
res = {}
for l in LAGS:
    x = np.array(acc[l]); res[l] = x[:,0].sum()/np.sqrt(x[:,1].sum()*x[:,2].sum())
    print(f'  lag {l*G/1000:+5.1f}s  corr {res[l]:+.4f}')
print('  Coinbase-first sum', round(sum(res[l] for l in LAGS if l>0),3), ' Kalshi-first sum', round(sum(res[l] for l in LAGS if l<0),3), ' same', round(res[0],3))
