"""G. Two last checks: (1) 'locked' outcomes in the final minute: model prob of a side >= 0.999 while that side's ask <= 0.99;
(2) the first 30 s after open (thin book?): Model 0 EV > 2c. First signal per market, fill at the book seen +50 / +250 ms."""
from lib import *
D = {k: v for k, v in np.load('decisions.npz').items()}
mi = D['mi'].astype(int); tau = D['tau']; p = D['p']; y = D['y']
def first(mask_y, mask_n, L):
    best = {}
    for side, mk in (('yes', mask_y), ('no', mask_n)):
        for i in np.flatnonzero(mk):
            if mi[i] in best and best[mi[i]][0] <= D['r'][i]: continue
            px0 = D['ask0'][i] if side == 'yes' else 1 - D['bid0'][i]
            pxL = D[f'ask{L}'][i] if side == 'yes' else 1 - D[f'bid{L}'][i]
            best[mi[i]] = (D['r'][i], px0, pxL, y[i] if side == 'yes' else 1 - y[i], p[i] if side == 'yes' else 1 - p[i])
    rows = [b for b in best.values() if b[2] <= b[1] + 1e-9 and b[2] <= 1]
    return np.array(rows).reshape(-1, 5)
for L in (50, 250):
    R = first((tau < 60) & (p >= .999) & (D['ask0'] <= .99), (tau < 60) & (p <= .001) & (D['bid0'] >= .01), L)
    if len(R):
        net = R[:,3] - R[:,2] - fee(R[:,2])
        print(f'(1) lock trades L={L}: n {len(R)}  mean price {R[:,2].mean():.4f}  won {R[:,3].mean():.3f}  losses {int((R[:,3]==0).sum())}  mean net {100*net.mean():+.2f}c  expected losses at paid price {np.sum(1-R[:,2]):.1f}')
    else: print(f'(1) lock trades L={L}: none')
for L in (50, 250):
    w = tau >= 870
    evy = p - D['ask0'] - fee(np.clip(D['ask0'],0,1)); evn = (1-p) - (1-D['bid0']) - fee(np.clip(1-D['bid0'],0,1))
    R = first(w & (D['ask0'] <= 1) & (evy > .02), w & (D['bid0'] >= 0) & (evn > .02), L)
    net = R[:,3] - R[:,2] - fee(R[:,2]); se = net.std(ddof=1)/np.sqrt(len(net))
    print(f'(2) open-minute EV>2c L={L}: n {len(R)}  mean paid {R[:,2].mean():.3f} model {R[:,4].mean():.3f} won {R[:,3].mean():.3f}  mean net {100*net.mean():+.2f}c  (SE {100*se:.2f}c)')
# our measured delays
lat = []
for t in list(D['mlist'])[:60]:
    top = load(t)['top']; lat.append(top[:,1] - top[:,0])
lat = np.concatenate(lat); print('\nbook update receive time minus exchange timestamp (ms): median', np.median(lat), ' p90', np.percentile(lat, 90), ' p99', np.percentile(lat, 99))
b5 = B5R - B5T; print('BRTI 5 Hz receive time minus index timestamp (ms): median', np.median(b5), ' p90', np.percentile(b5, 90))
