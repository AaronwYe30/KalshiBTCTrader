"""Features for the 15-min direction model at several decision times (seconds before close).
Markets: research P (close in [2026-09-23, 2026-11-01)) from labels; test: recorded markets closing >= 2026-11-29."""
import json, os, datetime, numpy as np
root = os.environ.get('KBOT_DATA', os.path.expanduser('~/mnt/KalshiBTCTrader/data'))
A = np.load('brti_1hz_all.npy'); TS = A[:,0].astype(np.int64); VS = A[:,1]
TAUS = [900, 840, 780, 720, 660, 600, 540, 480, 420, 360, 300, 240, 180, 120, 90, 60, 30]
ms = lambda y,m,d: int(datetime.datetime(y,m,d,tzinfo=datetime.timezone.utc).timestamp()*1000)
mk = []
for ln in open(f'{root}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] not in ('yes','no') or not r.get('usable', True): continue
    if ms(2026,9,23) <= r['close_ms'] < ms(2026,11,1):
        mk.append((r['ticker'], r['open_ms'], r['close_ms'], float(r['target']), r['result'] == 'yes', 'P'))
meta = json.load(open('meta_ds.json'))
for t, m in meta.items():
    if ms(2026,11,29) <= m['close'] < ms(2027,1,1):   # research E only; never Holdout E (D-038)
        mk.append((t, m['open'], m['close'], float(m['K']), m['result'] == 'yes', 'E'))
mk.sort(key=lambda x: x[2])
cl = np.array([m[2] for m in mk]); K = np.array([m[3] for m in mk]); Y = np.array([m[4] for m in mk], float)
prev = np.full(len(mk), 0.0)
for i in range(1, len(mk)):
    if cl[i] - cl[i-1] == 900000: prev[i] = 1.0 if Y[i-1] else -1.0
def val(t):        # last 1 Hz value at or before t, and its age
    k = np.searchsorted(TS, t, side='right') - 1
    return VS[np.maximum(k,0)], np.where(k >= 0, t - TS[np.maximum(k,0)], 1e12)
d1 = np.diff(VS); ok1 = np.diff(TS) == 1000
c1 = np.concatenate([[0], np.cumsum(np.where(ok1, d1, 0))]); c2 = np.concatenate([[0], np.cumsum(np.where(ok1, d1*d1, 0))]); cn = np.concatenate([[0], np.cumsum(ok1)])
def sig(t, w):
    j = np.searchsorted(TS, t, side='right') - 1; i = np.searchsorted(TS, t - w*1000, side='left'); i = np.minimum(i, j)
    n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
    return np.sqrt(np.maximum((s2 - s1*s1/np.maximum(n,1))/np.maximum(n-1,1), 1e-6)), n
from math import erfc, sqrt
rows = {}
for tau in TAUS:
    t = cl - tau*1000
    S, age = val(t); s15, n15 = sig(t, 900); s60, n60 = sig(t, 3600)
    if tau > 60:
        z = (S - K + 0.005) / (s15*np.sqrt(tau - 40))
    else:
        kk = np.arange(60); wt = cl[:,None] - 60000 + 1000*kk[None,:]
        wv, wa = val(wt.ravel()); wv = wv.reshape(wt.shape)
        known = wt <= t[:,None]
        d = np.maximum(0, (wt - t[:,None]) / 1000.0)
        npub = known.sum(1); mean = ((known*wv).sum(1) + (60-npub)*S)/60
        sd = s15*np.sqrt(((~known)*d*(2*(60-kk[None,:])-1)).sum(1))/60
        z = (mean - K + 0.005)/np.maximum(sd, 1e-9)
    f = {'z': np.clip(z, -8, 8)}
    for h in (10, 30, 60, 300, 900, 3600):
        Sh, ah = val(t - h*1000); f[f'r{h}'] = np.clip((S - Sh)/(s15*np.sqrt(h)), -6, 6)
    So, ao = val(cl - 900000)
    f['since_open'] = np.clip((S - So)/(s15*np.sqrt(max(900 - tau, 1))), -6, 6) if tau < 900 else np.zeros(len(cl))
    f['open_gap'] = np.clip((So - K)/(s15*np.sqrt(860)), -6, 6)
    f['vol_ratio'] = np.log(s15/s60); f['vol'] = np.log(s15)
    hr = ((cl - tau*1000) // 3600000) % 24
    f['hs'] = np.sin(2*np.pi*hr/24); f['hc'] = np.cos(2*np.pi*hr/24); f['prev'] = prev
    good = (age <= 5000) & (n15 >= 600) & (n60 >= 2400)
    rows[tau] = (f, good)
names = list(rows[900][0].keys())
X = np.stack([np.stack([rows[t][0][n] for n in names], 1) for t in TAUS])   # (ntau, nmk, nfeat)
G = np.stack([rows[t][1] for t in TAUS])
np.savez('m_feat.npz', X=X, G=G, Y=Y, cl=cl, K=K, split=np.array([m[5] for m in mk]), tick=np.array([m[0] for m in mk]), taus=np.array(TAUS), names=np.array(names))
print('markets', len(mk), 'research P', sum(m[5]=='P' for m in mk), 'test E', sum(m[5]=='E' for m in mk), 'features', names)
print('usable per tau', {t: int(G[i].sum()) for i, t in enumerate(TAUS)})
