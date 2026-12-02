from lib import *
ok = bad = nowin = 0; agree = tot = 0; cov = []
for t, m in sorted(META.items()):
    if not window_ok(m): nowin += 1
    else:
        A = settle_A(m); res = 'yes' if A >= m['K'] else 'no'
        if res == m['result'] and abs(A - m.get('A', A)) < 0.006: ok += 1
        else: bad += 1; print('MISMATCH', t, A, m.get('A'), m['K'], m['result'])
    d = load(t); top = d['top']; tk = d['tick']
    if len(top) == 0 or len(tk) == 0: cov.append((t, len(top), len(tk))); continue
    o = np.argsort(top[:,0], kind='stable'); top = top[o]
    sel = (tk[:,0] >= m['open']) & (tk[:,0] < m['close'] - 1000) & (tk[:,2] > 0) & (tk[:,3] < 1)
    tk = tk[sel]
    idx = np.searchsorted(top[:,0], tk[:,0], side='right') - 1
    v = idx >= 0
    bid = top[idx[v],2] / 1000; ask = top[idx[v],4] / 1000
    agree += np.sum((np.abs(bid - tk[v,2]) < 1e-6) & (np.abs(ask - tk[v,3]) < 1e-6)); tot += v.sum()
print('settlement recompute ok', ok, 'bad', bad, 'incomplete window', nowin)
print('book vs ticker exact top agreement (same exchange ts):', agree, '/', tot, f'{agree/tot:.4f}')
print('markets missing book or ticker:', cov)
