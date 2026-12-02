"""H2. Event study on our Coinbase feed: Coinbase mid moves >= $15 within 200 ms (by our receive time), tau 120-900 s.
Kalshi mid move in the same direction around the moment we received it."""
from lib import *
D = np.load('decisions.npz'); mlist = list(D['mlist'])
S = np.loadtxt('spot.csv', delimiter=','); S = S[np.argsort(S[:,4], kind='stable')]
cr = S[:,4].astype(np.int64); cm = (S[:,2] + S[:,3]) / 2
def step(tq, ts, vs):
    k = np.searchsorted(ts, tq, side='right') - 1; return np.where(k >= 0, vs[np.maximum(k,0)], np.nan)
OFF = [-1000, -500, -300, -200, -100, 0, 100, 200, 300, 500, 1000, 2000, 5000]
acc = []
for t in mlist:
    m = META[t]
    if m['open'] < cr[0] + 60000: continue
    top = load(t)['top']; o = np.argsort(top[:,1], kind='stable'); top = top[o]
    ok = (top[:,2] >= 0) & (top[:,4] >= 0); tr = top[ok,1]; mid = (top[ok,2] + top[ok,4]) / 2000.0
    s = (cr >= m['close'] - 900000) & (cr < m['close'] - 120000); rr = cr[s]; vv = cm[s]
    prev = step(rr - 200, cr, cm); jump = vv - prev
    ev = np.flatnonzero(np.abs(jump) >= 15)
    keep = []; last = -1e18
    for i in ev:                      # de-duplicate: one event per 2 s
        if rr[i] - last > 2000: keep.append(i); last = rr[i]
    if not keep: continue
    keep = np.array(keep)
    M = np.stack([step(rr[keep] + x, tr, mid) for x in OFF], 1)
    acc.append(np.sign(jump[keep])[:,None] * (M - M[:, [0]]))
A = np.concatenate(acc); A = A[~np.isnan(A).any(1)]; tot = A[:, -1].mean()
print('events', len(A))
for j, x in enumerate(OFF):
    print(f'  {x/1000:+5.1f}s  {100*A[:,j].mean():+.2f}c   share of the 5 s move {A[:,j].mean()/tot:5.0%}')
