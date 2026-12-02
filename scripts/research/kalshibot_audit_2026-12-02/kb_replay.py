"""Replay KalshiBot's betting rule (kalshi_btc15_bot.py, model research/direction_model.json) on all research data.
Rule: at 0:05, 1:00, 5:00, 10:00 into each window, p_final = 0.5*Kalshi mid + 0.5*model; buy the side whose
p - (ask + slippage) - fee >= 2c (higher Kelly if both); first qualifying checkpoint only; hold to settlement.
Model is always out-of-sample: research P by 5 date folds; recorded windows by a fit on research P only, and for
windows after the deployed model's training cutoff also the deployed file itself (what the bot really used)."""
import json, os, sys, datetime, numpy as np
UTC = datetime.timezone.utc
a = np.load('brti.npy'); TS = a[:, 0].astype(np.int64); VS = a[:, 1]
D = json.load(open('kb_mk.json')); mk = D['mk']; LT = D['lt']
QZ = np.load('quotes.npz'); Q = {t: QZ[t] for t in QZ.files}
DEP = json.load(open(os.path.expanduser('~/mnt/KalshiBot/research/direction_model.json')))
NAMES = DEP['names']; MT = [900, 840, 600, 300]; DEC = [895, 840, 600, 300]
cl = np.array([m['cl'] for m in mk], np.int64); K = np.array([m['K'] for m in mk]); Y = np.array([m['y'] for m in mk], float)
S_ = np.array([m['s'] for m in mk]); prev = np.array([m['prev'] for m in mk]); tick = [m['t'] for m in mk]
CUT = int(datetime.datetime(2026, 12, 2, 4, 30, tzinfo=UTC).timestamp() * 1000)   # deployed model trained on closes before ~this
def val(t):
    k = np.searchsorted(TS, t, side='right') - 1; kk = np.maximum(k, 0)
    return VS[kk], np.where(k >= 0, t - TS[kk], 10**12)
d1 = np.diff(VS); ok1 = np.diff(TS) == 1000
c1 = np.concatenate([[0], np.cumsum(np.where(ok1, d1, 0))]); c2 = np.concatenate([[0], np.cumsum(np.where(ok1, d1 * d1, 0))]); cn = np.concatenate([[0], np.cumsum(ok1)])
def sig(t, w):
    j = np.searchsorted(TS, t, side='right') - 1; i = np.minimum(np.searchsorted(TS, t - w * 1000, side='left'), j)
    n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
    return np.sqrt(np.maximum((s2 - s1 * s1 / np.maximum(n, 1)) / np.maximum(n - 1, 1), 1e-6)), n
def features(mt, tau):          # identical to research/r3_eval.py features(), evaluated at tau s before close
    t = cl - tau * 1000; S, age = val(t); s15, n15 = sig(t, 900); s60, n60 = sig(t, 3600)
    f = {'z': np.clip((S - K + 0.005) / (s15 * np.sqrt(tau - 40)), -8, 8)}
    for h in (10, 30, 60, 300, 900, 3600):
        Sh, _ = val(t - h * 1000); f[f'r{h}'] = np.clip((S - Sh) / (s15 * np.sqrt(h)), -6, 6)
    So, _ = val(cl - 900000)
    f['since_open'] = np.clip((S - So) / (s15 * np.sqrt(max(900 - tau, 1))), -6, 6) if mt != 900 else np.zeros(len(cl))
    f['open_gap'] = np.clip((So - K) / (s15 * np.sqrt(860)), -6, 6)
    f['vol_ratio'] = np.log(s15 / s60); f['vol'] = np.log(s15)
    hr = (t // 3600000) % 24; f['hs'] = np.sin(2 * np.pi * hr / 24); f['hc'] = np.cos(2 * np.pi * hr / 24); f['prev'] = prev
    return np.stack([f[n] for n in NAMES], 1), (age <= 5000) & (n15 >= 600) & (n60 >= 2400), S
def fit(Xm, y, lam):
    Xb = np.column_stack([np.ones(len(Xm)), Xm]); w = np.zeros(Xb.shape[1]); R = lam * np.eye(len(w)); R[0, 0] = 0
    for _ in range(60):
        p = 1 / (1 + np.exp(-Xb @ w)); g = Xb.T @ (p - y) + R @ w; H = (Xb * (p * (1 - p))[:, None]).T @ Xb + R
        st = np.linalg.solve(H, g); w -= st
        if np.abs(st).max() < 1e-9: break
    return w
pred = lambda w, Z: 1 / (1 + np.exp(-np.clip(np.column_stack([np.ones(len(Z)), Z]) @ w, -30, 30)))
isP = S_ == 'P'; isE = S_ == 'E'
PM = {}; PD = {}; SPOT = {}
for mt, tau in zip(MT, DEC):
    Xt, Gt, _ = features(mt, mt)              # training features exactly as r3_eval
    Xd, Gd, S = features(mt, tau)             # decision-time features
    lam = DEP['models'][str(mt)]['lam']
    p = np.full(len(cl), np.nan)
    idx = np.flatnonzero(isP & Gt); folds = np.array_split(idx, 5)
    for f in folds:                            # research P: 5 date folds
        trn = np.setdiff1d(idx, f); mu = Xt[trn].mean(0); sd = Xt[trn].std(0); sd[sd < 1e-9] = 1
        ff = f[Gd[f]]; p[ff] = pred(fit((Xt[trn] - mu) / sd, Y[trn], lam), (Xd[ff] - mu) / sd)
    mu = Xt[idx].mean(0); sd = Xt[idx].std(0); sd[sd < 1e-9] = 1; wP = fit((Xt[idx] - mu) / sd, Y[idx], lam)
    e = np.flatnonzero(isE & Gd); p[e] = pred(wP, (Xd[e] - mu) / sd)
    PM[mt] = p
    m = DEP['models'][str(mt)]; pd = np.full(len(cl), np.nan)
    pd[e] = pred(np.array(m['w']), (Xd[e] - np.array(m['mu'])) / np.array(m['sd'])); PD[mt] = pd
    SPOT[mt] = S
fee = lambda q: 0.07 * q * (1 - q)
def quote(i, tau, lag_ms=0):
    q = Q.get(tick[i]);
    if q is None: return None
    t = cl[i] - tau * 1000 + lag_ms; k = np.searchsorted(q[:, 0], t, side='right') - 1
    if k < 0 or t - q[k, 0] > 30000: return None
    return q[k, 2], q[k, 3]
def run(sel, which, slip, near, price_mode, cps=(0, 1, 2, 3)):
    out = []
    for i in np.flatnonzero(sel):
        for j in cps:
            mt, tau = MT[j], DEC[j]; pm = (PD if which == 'deployed' else PM)[mt][i]
            if np.isnan(pm): continue
            if S_[i] == 'P':
                lt = LT.get(f'{tick[i]}|{tau}')
                if lt is None: continue
                mid = lt; ya = min(lt + price_mode, .99); na = min(1 - lt + price_mode, .99)
            else:
                q = quote(i, tau)
                if q is None: continue
                yb, ya = q; na = 1 - yb if yb > 0 else 0
                if ya <= 0: continue
                mid = (yb + ya) / 2
            if near and abs(SPOT[mt][i] - K[i]) < near: continue
            pf = 0.5 * mid + 0.5 * pm; best = None
            for side, p, ask in (('Y', pf, ya), ('N', 1 - pf, na)):
                if not (0 < ask < 1): continue
                px = min(round(ask + slip, 4), .99); c = px + fee(px)
                if p - c < 0.02: continue
                kel = (p - c) / (1 - c)
                if best is None or kel > best[3]: best = (side, px, p, kel)
            if best:
                win = Y[i] if best[0] == 'Y' else 1 - Y[i]
                out.append(dict(i=int(i), cp=j, side=best[0], px=best[1], p=best[2], kel=best[3], win=win,
                                pnl=win - best[1] - fee(best[1]), day=int(cl[i] // 86400000), gap=float(SPOT[mt][i] - K[i])))
                break
    return out
def boot(rows, n=4000, seed=7):
    if len(rows) < 2: return (np.nan, np.nan)
    days = sorted({r['day'] for r in rows}); by = {d: [r['pnl'] for r in rows if r['day'] == d] for d in days}
    rng = np.random.default_rng(seed); ms = []
    for _ in range(n):
        pick = rng.choice(len(days), len(days)); v = np.concatenate([by[days[k]] for k in pick]); ms.append(v.mean())
    return np.percentile(ms, [0.5, 99.5])
def summ(label, rows):
    if not rows: print(f'{label:<58} bets    0'); return
    px = np.array([r['px'] for r in rows]); w = np.array([r['win'] for r in rows]); pnl = np.array([r['pnl'] for r in rows])
    z = (w.sum() - px.sum()) / np.sqrt((px * (1 - px)).sum()); lo, hi = boot(rows)
    by = [sum(r['cp'] == j for r in rows) for j in range(4)]
    print(f'{label:<58} bets {len(rows):>5}  paid {px.mean():.2f}  won {w.mean():.2f}  '
          f'profit/contract {100*pnl.mean():+6.2f}c (SE {100*pnl.std(ddof=1)/np.sqrt(len(rows)):.2f}; 99% day CI {100*lo:+.1f}..{100*hi:+.1f})  z {z:+.2f}  by cp {by}  NO-side {np.mean([r["side"]=="N" for r in rows]):.0%}')
    return rows
