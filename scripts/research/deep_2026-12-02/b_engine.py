"""B. Model 0 fair value at every received BRTI 5 Hz tick during each market, plus the Kalshi book
(by local receive time) at that moment and at +L ms. Output: decisions.npz (one row per decision)."""
from lib import *
LAT = [0, 50, 100, 250, 500, 1000, 2000, 5000]
erfc = np.frompyfunc(math.erfc, 1, 1)
# 1 Hz diffs for rolling sigma (only consecutive seconds)
t1 = B1T; v1 = B1V; r1 = B1[:,2].astype(np.int64)
dd = np.diff(v1); okd = np.diff(t1) == 1000
dd = np.where(okd, dd, 0.0); cnt = okd.astype(float)
cs1 = np.concatenate([[0], np.cumsum(dd)]); cs2 = np.concatenate([[0], np.cumsum(dd*dd)]); csn = np.concatenate([[0], np.cumsum(cnt)])
def sigma_at(ms):  # trailing 900 s of 1 Hz diffs whose end time <= ms
    j = np.searchsorted(t1, ms, side='right') - 1          # last 1Hz index at or before ms
    i = np.searchsorted(t1, ms - 900000, side='left')
    j = np.maximum(j, 0); i = np.minimum(i, j)
    n = csn[j] - csn[i]; s1 = cs1[j] - cs1[i]; s2 = cs2[j] - cs2[i]
    var = (s2 - s1*s1/np.maximum(n,1)) / np.maximum(n-1, 1)
    return np.sqrt(np.maximum(var, 0)), n
K60 = np.arange(60)
W = (2*(60-K60)-1).astype(float)
out = {k: [] for k in ['mi','r','tau','S','sig','p','y','bsz0','asz0'] + [f'bid{L}' for L in LAT] + [f'ask{L}' for L in LAT]}
mlist = sorted(t for t in META if META[t]['ntop'] > 0 and window_ok(META[t]))
for mi, t in enumerate(mlist):
    m = META[t]; top = load(t)['top']; o = np.argsort(top[:,1], kind='stable'); top = top[o]
    y = 1.0 if m['result'] == 'yes' else 0.0
    sel = (B5R >= m['open']) & (B5R < m['close'])
    r = B5R[sel]; S = B5V[sel]
    tau = (m['close'] - r) / 1000.0
    sig, n = sigma_at(r)
    # window values and their receive times
    wt = m['close'] - 60000 + 1000*K60
    wi = np.searchsorted(t1, wt); wv = v1[wi]; wr = r1[wi]
    known = wr[None,:] <= r[:,None]                         # (N,60)
    npub = known.sum(1)
    ksum = (known * wv[None,:]).sum(1)
    d = np.maximum(0.0, tau[:,None] - 60 + K60[None,:])
    smin = ((~known) * d * W[None,:]).sum(1)
    mean = (ksum + (60 - npub) * S) / 60.0
    sd = sig * np.sqrt(smin) / 60.0
    z = (m['K'] - 0.005 - mean) / np.where(sd > 0, sd, 1)
    p = np.where(sd > 0, 0.5*erfc(z/math.sqrt(2)).astype(float), (mean >= m['K'] - 0.005).astype(float))
    def book(at):
        k = np.searchsorted(top[:,1], at, side='right') - 1
        ok = k >= 0; k = np.maximum(k, 0)
        b = np.where(ok, top[k,2], -1)/1000.0; a = np.where(ok & (top[k,4] >= 0), top[k,4], 1000*2)/1000.0
        return b, a, np.where(ok, top[k,3], 0), np.where(ok, top[k,5], 0)
    b0, a0, bs0, as0 = book(r)
    out['mi'].append(np.full(len(r), mi)); out['r'].append(r); out['tau'].append(tau); out['S'].append(S); out['sig'].append(sig)
    out['p'].append(p); out['y'].append(np.full(len(r), y)); out['bsz0'].append(bs0); out['asz0'].append(as0)
    for L in LAT:
        b, a, _, _ = book(r + L); out[f'bid{L}'].append(b); out[f'ask{L}'].append(a)
np.savez('decisions.npz', **{k: np.concatenate(v) for k, v in out.items()}, mlist=np.array(mlist))
print('markets', len(mlist), 'decisions', sum(len(x) for x in out['r']))
