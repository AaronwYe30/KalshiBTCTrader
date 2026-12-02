"""Train one logistic model per decision time. Train: research P closes Sep 23-Oct 20; select L2 strength on
Oct 21-31; refit on all research P; final test on recorded markets Nov 29-Dec 2 (never used for any choice)."""
import json, datetime, numpy as np
F = np.load('m_feat.npz'); X, G, Y, cl, split, taus, names = F['X'], F['G'], F['Y'], F['cl'], F['split'], list(F['taus']), list(F['names'])
MP = np.load('m_market.npy')
cut = int(datetime.datetime(2026,10,21,tzinfo=datetime.timezone.utc).timestamp()*1000)
tr = (split == 'P') & (cl < cut); va = (split == 'P') & (cl >= cut); te = split == 'E'; allP = split == 'P'
def fit(Xm, y, lam):
    Xb = np.column_stack([np.ones(len(Xm)), Xm]); w = np.zeros(Xb.shape[1]); R = lam*np.eye(len(w)); R[0,0] = 0
    for _ in range(50):
        p = 1/(1+np.exp(-Xb@w)); g = Xb.T@(p-y) + R@w; H = (Xb*(p*(1-p))[:,None]).T@Xb + R
        step = np.linalg.solve(H, g); w -= step
        if np.abs(step).max() < 1e-8: break
    return w
def pred(w, Xm): return 1/(1+np.exp(-(np.column_stack([np.ones(len(Xm)), Xm])@w)))
def ll(p, y): p = np.clip(p, 1e-6, 1-1e-6); return -np.mean(y*np.log(p)+(1-y)*np.log(1-p))
def acc(p, y): return np.mean((p > 0.5) == (y == 1))
out = {'taus': [int(t) for t in taus], 'names': names, 'models': {}}
print(f"{'tau':>4} | {'val acc':>7} {'lam':>5} | TEST (Nov29-Dec2): {'n':>3} {'model':>6} {'Model0':>6} {'market':>6} | research P: {'model(val)':>10} {'market':>6} | test LL model/market")
for j, tau in enumerate(taus):
    Xt = X[j]; mu = Xt[allP & G[j]].mean(0); sd = Xt[allP & G[j]].std(0) + 1e-9; Z = (Xt - mu)/sd
    best = None
    for lam in (0.1, 1, 10, 100, 1000):
        w = fit(Z[tr & G[j]], Y[tr & G[j]], lam); l = ll(pred(w, Z[va & G[j]]), Y[va & G[j]])
        if best is None or l < best[0]: best = (l, lam, w)
    _, lam, wv = best
    vacc = acc(pred(wv, Z[va & G[j]]), Y[va & G[j]])
    w = fit(Z[allP & G[j]], Y[allP & G[j]], lam)
    k = te & G[j]; p = pred(w, Z[k]); y = Y[k]
    p0 = pred(np.array([0, 1.0]), X[j][k][:, [0]])   # Model 0 alone: sigmoid(z) is not exact Gaussian; use Phi below
    from math import erf
    p0 = 0.5*(1+np.vectorize(erf)(X[j][k][:,0]/np.sqrt(2)))
    m = MP[j][k]; mk_ = ~np.isnan(m)
    mPv = MP[j][va & G[j]]; mvk = ~np.isnan(mPv)
    mPacc = f"{acc(mPv[mvk], Y[va & G[j]][mvk]):.3f}" if mvk.sum() else '  -  '
    print(f"{tau:>4} | {vacc:7.3f} {lam:>5} | {k.sum():>23} {acc(p,y):6.3f} {acc(p0,y):6.3f} {acc(m[mk_], y[mk_]):6.3f} | {vacc:>21.3f} {mPacc:>6} | {ll(p,y):.3f}/{ll(np.clip(m[mk_],.001,.999), y[mk_]):.3f}")
    out['models'][int(tau)] = {'lam': float(lam), 'w': w.tolist(), 'mu': mu.tolist(), 'sd': sd.tolist(), 'val_acc': float(vacc), 'test_acc': float(acc(p,y)), 'test_n': int(k.sum())}
json.dump(out, open('m_model.json', 'w'), indent=1)
# what does the model lean on at the open and at 5 minutes left?
for tau in (900, 300):
    m = out['models'][tau]; ws = np.array(m['w'][1:]); o = np.argsort(-np.abs(ws))
    print(f'tau {tau} top weights:', ', '.join(f'{names[i]} {ws[i]:+.2f}' for i in o[:6]))
