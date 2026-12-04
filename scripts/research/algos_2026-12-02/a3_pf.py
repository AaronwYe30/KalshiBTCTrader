"""Step 3: particle filter (stochastic volatility + jumps, 1,000 particles) on de-seasonalized 1-minute BTC returns, and
MultiPath-style Monte Carlo: at each checkpoint, 2,000 future volatility paths (with random jumps) drawn from the particle cloud,
each giving a conditional normal for log(A/S) including the 60-s settlement average (final minute counts 1/3); the probability
is averaged over paths. Parameters from Sep-Oct only (KF phi/q; jump size/rate from returns beyond 6 robust SDs)."""
import numpy as np
from common import W, SPLIT, Phi
d = np.load(f'{W}/data.npz'); D, mb, mr = d['D'], d['mb'], d['mr']
k = np.load(f'{W}/kf.npz'); seas, PHI, Q = k['seas'], float(k['PHI']), float(k['Q'])
u = mr / np.exp(seas / 2); fit = mb < SPLIT
sc = 1.4826 * np.median(np.abs(u[fit])); big = fit & (np.abs(u) > 6 * sc)
LAM = big.sum() / fit.sum(); SJ2 = float((u[big] ** 2).mean()) if big.any() else (10 * sc) ** 2
vu = (u[fit] ** 2).mean(); MU = np.log(max((vu - LAM * SJ2) / (1 - LAM), 1e-14)) - 0.5 * Q / (1 - PHI ** 2)
print(f'PF params: phi {PHI} q {Q} mu {MU:.3f}  jump rate/min {LAM:.4f}  jump sd {np.sqrt(SJ2)/sc:.1f}x typical')
rng = np.random.default_rng(7); N, M = 1000, 2000
h = MU + np.sqrt(Q / (1 - PHI ** 2)) * rng.standard_normal(N); w = np.full(N, 1.0 / N)
need = {}
for wi, r in enumerate(D):
    T = int(r[0])
    for ci, cp in enumerate((600, 300, 120)):
        j = (T - cp - mb[0]) // 60; need.setdefault(int(j), []).append((wi, ci, (cp - 60) // 60, r[4 + 4 * ci + 2], r[1]))
P_pf = np.full((len(D), 3), np.nan); ev = np.empty(len(u)); jp = np.empty(len(u)); lv = np.empty(len(u))
L2PI = np.log(2 * np.pi)
for j in range(len(u)):
    h = MU + PHI * (h - MU) + np.sqrt(Q) * rng.standard_normal(N)
    v0 = np.exp(h); v1 = v0 + SJ2; x = u[j] ** 2
    l0 = np.log1p(-LAM) - 0.5 * (L2PI + np.log(v0) + x / v0); l1 = np.log(LAM) - 0.5 * (L2PI + np.log(v1) + x / v1)
    mx = np.maximum(l0, l1); lik = mx + np.log(np.exp(l0 - mx) + np.exp(l1 - mx))
    lw = np.log(w) + lik; lw -= lw.max(); w = np.exp(lw); w /= w.sum()
    jp[j] = float((w * np.exp(l1 - lik)).sum()); ev[j] = float((w * v0).sum()); lv[j] = float((w * h).sum())
    if j in need:
        for wi, ci, n, S, K in need[j]:
            idx = rng.choice(N, M, p=w); hh = h[idx].copy(); V = np.zeros(M); jc = np.zeros(M)
            for kk in range(1, n + 2):
                hh = MU + PHI * (hh - MU) + np.sqrt(Q) * rng.standard_normal(M)
                f = 1 / 3 if kk == n + 1 else 1.0; sf = np.exp(seas[min(j + kk, len(seas) - 1)])
                V += f * np.exp(hh) * sf; jc += f * (rng.random(M) < LAM) * SJ2 * sf
            P_pf[wi, ci] = float(Phi(np.log(S / K) / np.sqrt(V + jc)).mean())
    if 1.0 / (w * w).sum() < N / 2:                        # systematic resampling
        cs = np.cumsum(w); cs[-1] = 1.0; pos = (rng.random() + np.arange(N)) / N
        h = h[np.searchsorted(cs, pos)]; w = np.full(N, 1.0 / N)
np.savez(f'{W}/pf.npz', P_pf=P_pf, ev=ev, jp=jp, lv=lv, MU=MU, LAM=LAM, SJ2=SJ2)
print('PF probabilities computed:', np.isfinite(P_pf).sum(), 'of', P_pf.size)
