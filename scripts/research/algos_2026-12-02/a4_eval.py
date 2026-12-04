"""Step 4: every method vs Kalshi's real prices. Parametric methods fit on Sep 23-Oct 31; learned models train on Sep 23-Oct 20 and
calibrate/stop on Oct 21-31; everything is tested on November (D-039). Metrics at 10/5/2 min left: log loss vs Kalshi's mid;
blend test (does the method add anything to Kalshi's price?); one bet per window at the real ask after the 10-lot fee when the
method's edge >= theta; a CEM-tuned betting rule (fit Sep-Oct, test Nov); event-triggered and high-confidence variants."""
import numpy as np
from common import W, REPO, SPLIT, Phi, fee10, clip, logloss, logit, fit_logistic, day_boot
from models import GBDT, Isotonic, MLP
d = np.load(f'{W}/data.npz'); D, mr = d['D'], d['mr']
F = np.load(f'{W}/feat.npy'); pf = np.load(f'{W}/pf.npz'); kf = np.load(f'{W}/kf.npz')
ev, jp, seas = pf['ev'], pf['jp'], kf['seas']
OCT21 = 1792540800; CPS = (600, 300, 120)
nw = len(D); T, Y = D[:, 0], D[:, 3]; day = ((T - 5 * 3600) // 86400).astype(int)
fitw, testw = T < SPLIT, T >= SPLIT
BID = np.stack([D[:, 4 + 4 * c] for c in range(3)], 1); ASK = np.stack([D[:, 5 + 4 * c] for c in range(3)], 1); MID = (BID + ASK) / 2
NOA = 1 - BID
ridx = np.array([[w * 13 + (cp - 120) // 60 for cp in CPS] for w in range(nw)])
j = F[:, 18].astype(int); sg = F[:, 6]; tau = F[:, 1]
lpf = np.log(ev[j]) + seas[j] - np.log(sg ** 2 * 60)
XF = np.column_stack([F[:, 7], F[:, 8], tau / 60, F[:, 10:15], F[:, 15:18], lpf, jp[j]])
pat = np.stack([mr[j - 29 + k] for k in range(30)], 1) / (sg * np.sqrt(60))[:, None]
pp = pat.reshape(len(F), 6, 5); XM = np.column_stack([XF, pp.mean(2), pp.std(2)])
yr = F[:, 3]; Tr = F[:, 2]; tr, ca, te = Tr < OCT21, (Tr >= OCT21) & (Tr < SPLIT), Tr >= SPLIT
L = []; P = {}
def at_cp(v): return v[ridx]

z0, zk = F[:, 7], F[:, 8]
P['Kalshi mid (benchmark)'] = MID
P['Model 0 (normal, 15-min vol)'] = at_cp(Phi(z0))
def kappa(z):
    m = fitw[ridx.ravel() // 13].reshape(-1)
    zz, yy = z[ridx].ravel()[m], np.repeat(Y, 3)[m]
    ks = np.linspace(0.5, 2.5, 81); ll = [logloss(Phi(zz / k), yy).mean() for k in ks]; return ks[int(np.argmin(ll))]
k0, kk = kappa(z0), kappa(zk)
P['Model 0, width fitted'] = at_cp(Phi(z0 / k0))
P['Kalman filter vol (+time of day)'] = at_cp(Phi(zk / kk))
P['Particle filter + MultiPath paths'] = pf['P_pf']
# conformal: residuals in volatility units, empirical survival
e0 = np.log(D[F[:, 0].astype(int), 2] / F[:, 4]) / (sg * np.sqrt(tau - 40)); x0 = np.log(F[:, 5] / F[:, 4]) / (sg * np.sqrt(tau - 40))
ek = np.log(D[F[:, 0].astype(int), 2] / F[:, 4]) / np.sqrt(F[:, 9]); xk = np.log(F[:, 5] / F[:, 4]) / np.sqrt(F[:, 9])
def surv(cal, x):
    c = np.sort(cal); return (len(c) - np.searchsorted(c, x, side='left') + 1) / (len(c) + 2)
def conformal_split(e, x):
    out = np.full((nw, 3), np.nan)
    for ci, cp in enumerate(CPS):
        cal = e[(tau == cp) & (Tr < SPLIT)]; rows = ridx[:, ci]; out[:, ci] = surv(cal, x[rows])
    return out
def conformal_roll(e, x, days=14):
    out = np.full((nw, 3), np.nan); dr = ((Tr - 5 * 3600) // 86400).astype(int)
    for ci, cp in enumerate(CPS):
        m = tau == cp
        for dd in np.unique(day):
            cal = e[m & (dr >= dd - days) & (dr < dd)]
            if len(cal) < 300: continue
            ws = np.flatnonzero(day == dd); out[ws, ci] = surv(cal, x[ridx[ws, ci]])
    return out
P['Conformal, split (on Model 0)'] = conformal_split(e0, x0)
P['Conformal, rolling 14 d (EnbPI/ACI-style, on KF)'] = conformal_roll(ek, xk)
iso = Isotonic().fit(Phi(z0[ridx[fitw]].ravel()), np.repeat(Y[fitw], 3)); P['Model 0 + isotonic'] = iso.predict(at_cp(Phi(z0)))
# learned models on all decision minutes
mu_, sd_ = XF[tr].mean(0), XF[tr].std(0) + 1e-9; Xs = np.column_stack([np.ones(len(XF)), (XF - mu_) / sd_])
b = fit_logistic(Xs[tr], yr[tr], l2=1.0); raw = 1 / (1 + np.exp(-Xs @ b))
pl = fit_logistic(np.column_stack([np.ones(ca.sum()), logit(raw[ca])]), yr[ca])
P['Logistic L2, 13 features + Platt'] = at_cp(1 / (1 + np.exp(-(pl[0] + pl[1] * logit(raw)))))
g = GBDT(rounds=200, lr=0.05, depth=3).fit(XF[tr], yr[tr]); rg = g.predict(XF)
ig = Isotonic().fit(rg[ca], yr[ca]); P['Boosted trees (LightGBM-style) + isotonic'] = at_cp(ig.predict(rg))
mlp = MLP(hidden=32, epochs=40).fit(XM[tr], yr[tr], XM[ca], yr[ca]); rm = mlp.predict(XM)
pm = fit_logistic(np.column_stack([np.ones(ca.sum()), logit(rm[ca])]), yr[ca])
P['Neural net on 30-min patches (PatchTST/N-HiTS stand-in)'] = at_cp(1 / (1 + np.exp(-(pm[0] + pm[1] * logit(rm)))))

def trade(Pm, wmask, theta, lo=0.0, hi=1.0, cps=(0, 1, 2)):
    v = np.isfinite(Pm) & np.isfinite(ASK) & wmask[:, None]; cm = np.zeros(3, bool); cm[list(cps)] = True; v &= cm[None, :]
    ey = Pm - ASK - fee10(np.nan_to_num(ASK, nan=0.5)); en = (1 - Pm) - NOA - fee10(np.nan_to_num(NOA, nan=0.5))
    yo = v & (ey >= theta) & (ASK >= lo) & (ASK <= hi); no = v & ~yo & (en >= theta) & (NOA >= lo) & (NOA <= hi)
    anyb = yo | no; has = anyb.any(1); rows = np.flatnonzero(has); c = np.argmax(anyb[rows], 1)
    isy = yo[rows, c]; px = np.where(isy, ASK[rows, c], NOA[rows, c]); win = np.where(isy, Y[rows], 1 - Y[rows])
    return px, win, win - px - fee10(px), day[rows]

L.append('ALGORITHM BAKE-OFF (exploratory, 2026-12-02). Fit: Sep 23-Oct 31 (learned: train to Oct 20, calibrate Oct 21-31). '
         f'Test: November, {testw.sum()} windows x 3 checkpoints (10/5/2 min left), real Kalshi 1-minute bid/ask.')
L.append(f'Model 0 width factor {k0:.2f}, Kalman width factor {kk:.2f} (fitted on Sep-Oct).\n')
L.append('1) Accuracy vs Kalshi, November (log loss; diff = Kalshi minus method, positive = method more accurate) and blend test')
L.append('   (blend = Kalshi price + method fitted on held-out Sep-Oct data; gain = log-loss improvement on November; weight on method):')
L.append(f'   {"method":<55} {"logloss":>8} {"diff vs Kalshi":>17} {"blend gain":>17} {"weight":>7}')
ym = np.repeat(Y, 3).reshape(nw, 3); dm = np.repeat(day, 3).reshape(nw, 3)
for name, Pm in P.items():
    m = testw[:, None] & np.isfinite(Pm) & np.isfinite(MID)
    llm, llk = logloss(Pm[m], ym[m]), logloss(MID[m], ym[m]); dmu, dse = day_boot(llk - llm, dm[m])
    if name.startswith('Kalshi'):
        L.append(f'   {name:<55} {llk.mean():8.4f}'); continue
    learned = name.split(',')[0] in ('Logistic L2', 'Boosted trees (LightGBM-style) + isotonic') or name.startswith(('Logistic', 'Boosted', 'Neural'))
    cm_ = (np.isfinite(Pm) & np.isfinite(MID)) & ((T >= OCT21) & (T < SPLIT) if learned else fitw)[:, None]
    Xb = np.column_stack([np.ones(cm_.sum()), logit(MID[cm_]), logit(Pm[cm_])]); bb = fit_logistic(Xb, ym[cm_])
    b1 = fit_logistic(Xb[:, :2], ym[cm_])
    pb = 1 / (1 + np.exp(-(bb[0] + bb[1] * logit(MID[m]) + bb[2] * logit(Pm[m])))); p1 = 1 / (1 + np.exp(-(b1[0] + b1[1] * logit(MID[m]))))
    gmu, gse = day_boot(logloss(p1, ym[m]) - logloss(pb, ym[m]), dm[m])
    L.append(f'   {name:<55} {llm.mean():8.4f} {dmu:+8.4f} ({dse:.4f}) {gmu:+8.4f} ({gse:.4f}) {bb[2]:+7.2f}')
L.append('\n2) Betting: one bet per window, first checkpoint where the method beats the real ask by >= theta after the 10-lot fee')
L.append(f'   {"method":<55} {"theta":>5} {"Sep-Oct n / P&L c (SE)":>27} {"November n / P&L c (SE)":>27}')
for name, Pm in P.items():
    if name.startswith('Kalshi'): continue
    for th in (0.03, 0.05):
        cells = []
        for wm in (fitw, testw):
            px, win, pnl, dd = trade(Pm, wm, th)
            if len(pnl) < 5: cells.append(f'{len(pnl):>5}            -'); continue
            mu, se = day_boot(pnl, dd); cells.append(f'{len(pnl):>5} {100*mu:+7.2f} ({100*se:4.2f})')
        L.append(f'   {name:<55} {100*th:>4.0f}c {cells[0]:>27} {cells[1]:>27}')
L.append('   (Sep-Oct is in-sample or near it for every method; November is the fair column.)')
# CEM-tuned rule
L.append('\n3) Cross-Entropy Method: tune theta, model-vs-Kalshi weight, price band and checkpoint on Sep-Oct; test on November')
rng = np.random.default_rng(11)
def obj(Pm, x, wm):
    th, wg, lo, wd, cs = x; cps = [(0, 1, 2), (0,), (1,), (2,)][int(np.clip(cs, 0, 3.999))]
    Pu = wg * Pm + (1 - wg) * MID; px, win, pnl, dd = trade(Pu, wm, th, lo, min(lo + wd, 0.99), cps)
    if len(pnl) < 50: return -10.0, len(pnl), np.nan, np.nan, dd, pnl
    return pnl.mean() / (pnl.std(ddof=1) / np.sqrt(len(pnl))), len(pnl), pnl.mean(), None, dd, pnl
lo_b, hi_b = np.array([0, 0, 0.02, 0.1, 0]), np.array([0.15, 1, 0.6, 0.97, 3.999])
for name in ('Model 0, width fitted', 'Kalman filter vol (+time of day)', 'Particle filter + MultiPath paths', 'Boosted trees (LightGBM-style) + isotonic'):
    mu_c, sd_c = (lo_b + hi_b) / 2, (hi_b - lo_b) / 2
    for it in range(20):
        X = np.clip(rng.normal(mu_c, sd_c, (200, 5)), lo_b, hi_b); sc = np.array([obj(P[name], x, fitw)[0] for x in X])
        el = X[np.argsort(sc)[-20:]]; mu_c, sd_c = el.mean(0), el.std(0) + 1e-4
    best = X[int(np.argmax(sc))]; s_in = obj(P[name], best, fitw); s_out = obj(P[name], best, testw)
    def fmt(s):
        if s[1] < 5: return f'{s[1]} bets'
        mu, se = day_boot(s[5], s[4]); return f'{s[1]} bets, {100*mu:+.2f}c (SE {100*se:.2f})'
    L.append(f'   {name:<45} best Sep-Oct t {s_in[0]:+.2f}: {fmt(s_in)}  ->  November: {fmt(s_out)}')
    L.append(f'      rule: theta {100*best[0]:.1f}c, weight on method {best[1]:.2f}, prices {best[2]:.2f}-{min(best[2]+best[3],0.99):.2f}, '
             f'checkpoints {["all","10 min","5 min","2 min"][int(best[4])]}')
# event-triggered and high-confidence (the user's two framings), boosted trees, November
pg = P['Boosted trees (LightGBM-style) + isotonic']; m5 = at_cp(F[:, 11])
trig = np.where(np.abs(m5) > 2, pg, np.nan)
px, win, pnl, dd = trade(trig, testw, 0.03)
L.append('\n4) Your framings, boosted trees, November:')
if len(pnl) >= 5:
    mu, se = day_boot(pnl, dd); L.append(f'   event-triggered (only after a 5-min move > 2 sd), theta 3c: {len(pnl)} bets, {100*mu:+.2f}c (SE {100*se:.2f})')
for lab, cond, side in (('model >= 65% -> buy YES at ask', pg >= 0.65, 1), ('model <= 35% -> buy NO at ask', pg <= 0.35, 0)):
    m = testw[:, None] & cond & np.isfinite(ASK)
    px = ASK[m] if side else NOA[m]; win = ym[m] if side else 1 - ym[m]; pnl = win - px - fee10(px)
    mu, se = day_boot(pnl, dm[m]); L.append(f'   {lab}: {m.sum()} checkpoint quotes, won {win.mean():.3f}, paid {px.mean():.3f}, P&L {100*mu:+.2f}c (SE {100*se:.2f})')
L.append('\nLooks in this report: ~60 (11 methods x accuracy, blend, 2 thetas x 2 periods, 4 CEM, 3 extras); ~0.6 expected beyond 99% by chance.')
out = f'{REPO}/docs/research/algos_2026-12-02/report.txt'; open(out, 'w').write('\n'.join(L) + '\n'); print('\n'.join(L))
