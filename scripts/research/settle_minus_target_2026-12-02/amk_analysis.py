"""Settlement minus target (D = A - K) per window: description, and every pattern known at the window's open
(previous results, streaks, size of the last move, time of day, weekday, BTC's position vs the target at the open),
tested against what the market charges. Research P (Sep 23-Oct 31) finds; recorded windows (Nov 29+) check, with the
real Kalshi quote at the open. Holdout P never loaded."""
import json, math, datetime, numpy as np
from math import erf, sqrt
UTC = datetime.timezone.utc
R = json.load(open('amk_rows.json'))
PHI = np.vectorize(lambda x: 0.5 * (1 + erf(x / sqrt(2))))
cl = np.array([r['cl'] for r in R], np.int64); K = np.array([r['K'] for r in R]); A = np.array([r['A'] for r in R])
D = A - K; Y = (D >= 0).astype(float); S = np.array([r['s'] for r in R]); okf = np.array([r['okf'] for r in R])
s15 = np.array([r['s15'] for r in R]); S0 = np.array([r['S0'] for r in R])
sdD = s15 * np.sqrt(880); Z = D / sdD
P0 = np.clip(PHI((S0 - K) / (s15 * np.sqrt(860))), 1e-4, 1 - 1e-4)          # Model 0 at the open
et_off = np.where(cl < 1793422800000, 4, 5) * 3600000                          # EDT until Nov 1 2026 06:00 UTC, then EST
op_et = cl - 900000 - et_off
hour = (op_et // 3600000) % 24; wday = ((op_et // 86400000) + 3) % 7         # 0 = Monday (1970-01-01 was a Thursday)
day = op_et // 86400000
cons = np.r_[False, np.diff(cl) == 900000]                                     # previous window exists
prevY = np.r_[np.nan, Y[:-1]]; prevZ = np.r_[np.nan, Z[:-1]]
streak = np.zeros(len(R), int)                                                 # same-direction results in a row ending at t-1 (signed)
for i in range(1, len(R)):
    if not cons[i]: continue
    s = 1 if Y[i-1] else -1
    streak[i] = s if (streak[i-1] == 0 or np.sign(streak[i-1]) != s or not cons[i-1]) else streak[i-1] + s
    if cons[i-1] and np.sign(streak[i-1]) == s: streak[i] = streak[i-1] + s
    else: streak[i] = s
out = []
def pr(*a): s = ' '.join(str(x) for x in a); print(s); out.append(s)
fee = lambda q: 0.07 * q * (1 - q)
NT = [0]                                                                       # count of significance tests
def cluster_mean(x, d):
    u = np.unique(d); m = x.mean(); g = np.array([np.sum(x[d == k] - m) for k in u])
    return m, sqrt(np.sum(g ** 2)) / len(x)
def ptest(label, sel, target_y, base, d):
    """win rate of target_y in sel vs base probability; day-clustered z."""
    NT[0] += 1
    n = int(sel.sum())
    if n < 20: pr(f'  {label:<46} n {n:>5}  (too few)'); return
    x = target_y[sel] - base[sel]; m, se = cluster_mean(x, d[sel]); se = max(se, sqrt(np.sum(base[sel]*(1-base[sel])))/n)
    pr(f'  {label:<46} n {n:>5}  happened {target_y[sel].mean():6.1%}  expected {base[sel].mean():6.1%}  diff {100*m:+5.1f} pts (z {m/se if se>0 else 0:+.2f})')
for name, sp in (('RESEARCH P  Sep 23 - Oct 31', 'P'), ('RECORDED  Nov 29 - Dec 2', 'E')):
    m = S == sp; d = D[m]; z = Z[m & okf]
    pr(f'\n=== {name}: {m.sum()} windows ===')
    pr(f'settlement - target ($): mean {d.mean():+.2f}  median {np.median(d):+.2f}  SD {d.std():.2f}  mean |D| {np.abs(d).mean():.2f}  '
       f'5/25/75/95%: {np.percentile(d,[5,25,75,95]).round(1).tolist()}  min {d.min():.2f}  max {d.max():.2f}')
    mm, se = cluster_mean(d, day[m]); pr(f'drift: mean D {mm:+.2f} $ per window (day-clustered SE {se:.2f}, z {mm/se:+.2f})'); NT[0] += 1
    pr(f'settled YES (>= target) {Y[m].mean():.1%}; exact ties {int((d == 0).sum())}; |D| < $5 {np.mean(np.abs(d)<5):.1%}, < $12 {np.mean(np.abs(d)<12):.1%}, < $25 {np.mean(np.abs(d)<25):.1%}')
    pr(f'scaled by recent volatility (z = D / expected SD): SD {z.std():.2f} (1.00 = volatility forecast right), kurtosis {((z-z.mean())**4).mean()/z.var()**2:.1f} (3 = normal); |z|>3: {np.mean(np.abs(z)>3):.2%} (normal 0.27%)')
    mh = m & okf
    pr('-- does the last window predict the next? (null: autocorrelation +0.011 from the 60-s averaging, i.e. ~50.4% same direction)')
    c = mh & cons & okf[np.r_[0, np.arange(len(R)-1)]]
    for lag in (1, 2, 3, 4):
        idx = np.flatnonzero(c); idx = idx[idx >= lag]; idx = idx[(cl[idx] - cl[idx-lag]) == lag*900000]
        r_ = np.corrcoef(Z[idx], Z[idx-lag])[0, 1]; NT[0] += 1
        pr(f'  autocorrelation lag {lag}: {r_:+.3f} (SE {1/sqrt(len(idx)):.3f}, n {len(idx)})')
    same = (Y == prevY).astype(float); half = np.full(len(R), 0.504)
    ptest('same direction as last window', m & cons, same, half, day)
    for k in (2, 3, 4, 5):
        sel = m & cons & (np.abs(streak) >= k) if k == 5 else m & cons & (np.abs(streak) == k)
        cont = (np.sign(streak) == np.where(Y == 1, 1, -1)).astype(float)
        ptest(f'after {k}{"+" if k == 5 else ""} in a row: continues', sel, cont, half, day)
    for lo, hi, lab in ((2, 99, 'last move big (|z| >= 2)'), (1, 2, 'last move medium (1 <= |z| < 2)'), (0, 0.5, 'last move small (|z| < 0.5)')):
        sel = m & cons & (np.abs(prevZ) >= lo) & (np.abs(prevZ) < hi)
        ptest(f'{lab}: same direction again', sel, same, half, day)
    pr('-- BTC vs target at the open (Model 0 at the open) — calibration: does the result follow the opening gap more or less than fair?')
    for lo, hi in ((0, .3), (.3, .45), (.45, .55), (.55, .7), (.7, 1.01)):
        ptest(f'opening fair value {lo:.2f}-{min(hi,1):.2f}: YES', m & okf & (P0 >= lo) & (P0 < hi), Y, P0, day)
pr('\n=== Time of day and weekday (research P; ET; 99% flag |z| > 2.58) ===')
m = (S == 'P'); half = np.full(len(R), 0.5); flags = []
for h in range(24):
    sel = m & (hour == h); x = Y[sel] - 0.5; mm, se = cluster_mean(x, day[sel]); se = max(se, 0.5/sqrt(sel.sum())); zz = mm/se; NT[0] += 1
    pr(f'  {h:02d}:00 ET  n {sel.sum():>4}  YES {Y[sel].mean():.1%}  mean D {D[sel].mean():+7.2f}  mean |D| {np.abs(D[sel]).mean():6.1f}  z {zz:+.2f}{"  <--" if abs(zz)>2.58 else ""}')
    if abs(zz) > 2.58: flags.append(('hour', h, zz))
for w, nm in enumerate(['Mon','Tue','Wed','Thu','Fri','Sat','Sun']):
    sel = m & (wday == w); x = Y[sel] - 0.5; mm, se = cluster_mean(x, day[sel]); se = max(se, 0.5/sqrt(sel.sum())); zz = mm/se; NT[0] += 1
    dd = np.unique(day[sel]); per = [Y[sel & (day == k)].mean() for k in dd]
    lt = np.array([R[i].get('lt600', np.nan) for i in np.flatnonzero(sel)]); okl = ~np.isnan(lt)
    pr(f'  {nm}  n {sel.sum():>4}  YES {Y[sel].mean():.1%}  mean D {D[sel].mean():+7.2f}  mean |D| {np.abs(D[sel]).mean():6.1f}  z {zz:+.2f}{"  <--" if abs(zz)>2.58 else ""}')
    pr(f'       per day YES: {[round(100*p) for p in per]}; at 10 min left the market (last trade) was off by {100*np.mean(Y[np.flatnonzero(sel)][okl]-lt[okl]):+.1f} pts')
    if abs(zz) > 2.58: flags.append(('weekday', nm, zz))
for f_ in flags:
    sel = (S == 'E') & ((hour == f_[1]) if f_[0] == 'hour' else (wday == ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].index(f_[1])))
    pr(f'  flag {f_} on recorded windows: n {sel.sum()} YES {Y[sel].mean() if sel.any() else float("nan"):.1%}')
# ---- combined model of everything known at the open, fit on research P only
def fit(X, y, lam=1.0):
    Xb = np.column_stack([np.ones(len(X)), X]); w = np.zeros(Xb.shape[1]); Rg = lam*np.eye(len(w)); Rg[0,0] = 0
    for _ in range(50):
        p = 1/(1+np.exp(-Xb@w)); st = np.linalg.solve((Xb*(p*(1-p))[:,None]).T@Xb + Rg, Xb.T@(p-y) + Rg@w); w -= st
        if np.abs(st).max() < 1e-10: break
    return w
pred = lambda w, X: 1/(1+np.exp(-np.clip(np.column_stack([np.ones(len(X)), X])@w, -30, 30)))
lg = lambda p: np.log(p/(1-p))
ll = lambda p, y: float(-np.mean(y*np.log(np.clip(p,1e-4,1-1e-4)) + (1-y)*np.log(np.clip(1-p,1e-4,1-1e-4))))
def feats():
    return np.column_stack([lg(P0), np.nan_to_num(np.where(prevY==1,1,-1)*cons), np.nan_to_num(np.clip(prevZ,-4,4))*cons, np.clip(streak,-5,5),
                            np.sin(2*np.pi*hour/24), np.cos(2*np.pi*hour/24), (wday>=5).astype(float)])
FN = ['logit(opening fair)', 'last result (+1/-1)', 'last move z', 'streak (signed)', 'hour sin', 'hour cos', 'weekend']
X = feats(); g = okf & (S=='P') & cons
pr('\n=== Everything known at the open, combined (logistic, research P, 5 day-folds out of sample) ===')
idx = np.flatnonzero(g); days = np.unique(day[idx]); folds = np.array_split(days, 5); pcv = np.full(len(R), np.nan); pcv0 = np.full(len(R), np.nan)
for f in folds:
    te = idx[np.isin(day[idx], f)]; tr = idx[~np.isin(day[idx], f)]
    mu, sd = X[tr].mean(0), X[tr].std(0)+1e-9
    pcv[te] = pred(fit((X[tr]-mu)/sd, Y[tr]), (X[te]-mu)/sd)
    pcv0[te] = pred(fit((X[tr][:, :1]-mu[:1])/sd[:1], Y[tr]), (X[te][:, :1]-mu[:1])/sd[:1])
pr(f'  log loss: Model 0 at open {ll(P0[idx], Y[idx]):.4f} | recalibrated opening gap only {ll(pcv0[idx], Y[idx]):.4f} | all features {ll(pcv[idx], Y[idx]):.4f}  (lower = better)')
mu, sd = X[idx].mean(0), X[idx].std(0)+1e-9; wP = fit((X[idx]-mu)/sd, Y[idx])
base = ll(pred(fit((X[idx][:, :1]-mu[:1])/sd[:1], Y[idx]), (X[idx][:, :1]-mu[:1])/sd[:1]), Y[idx])
for j in range(1, X.shape[1]):
    cols = [0, j]; w2 = fit((X[idx][:, cols]-mu[cols])/sd[cols], Y[idx]); l2 = ll(pred(w2, (X[idx][:, cols]-mu[cols])/sd[cols]), Y[idx])
    LR = 2*len(idx)*(base - l2); NT[0] += 1
    pr(f'  adding {FN[j]:<22}: likelihood-ratio {LR:5.2f} (99% needs > 6.63)  weight {w2[2]:+.3f}')
# ---- recorded windows: real price at the open
pr('\n=== Recorded windows: Kalshi price at the open (5 s in) ===')
E = np.flatnonzero((S=='E') & okf & np.array(['ask_o' in r for r in R]))
mid = np.array([(R[i]['bid_o']+R[i]['ask_o'])/2 for i in E]); ya = np.array([R[i]['ask_o'] for i in E]); yb = np.array([R[i]['bid_o'] for i in E])
pr(f'  n {len(E)}; spread at open: median {np.median(ya-yb)*100:.1f}c; market mid vs Model 0 at open: corr {np.corrcoef(mid, P0[E])[0,1]:.3f}, mean |diff| {np.abs(mid-P0[E]).mean()*100:.1f}c')
pr(f'  log loss: market mid {ll(mid, Y[E]):.4f} | Model 0 {ll(P0[E], Y[E]):.4f} | research-P model, all features {ll(pred(wP, (X[E]-mu)/sd), Y[E]):.4f}')
pm = pred(wP, (X[E]-mu)/sd)
for th in (0.02, 0.05):
    rows = []
    for k, i in enumerate(E):
        for side, p, ask in (('Y', pm[k], ya[k]), ('N', 1-pm[k], 1-yb[k])):
            if p - ask - fee(ask) >= th:
                win = Y[i] if side == 'Y' else 1-Y[i]; rows.append((ask, win, win-ask-fee(ask))); break
    r_ = np.array(rows) if rows else np.zeros((0,3)); NT[0] += 1
    if len(r_) > 1: pr(f'  bet at the open when research-P model beats ask+fee by {int(th*100)}c: {len(r_)} bets, paid {r_[:,0].mean():.2f}, won {r_[:,1].mean():.2f}, profit/contract {100*r_[:,2].mean():+.2f}c (SE {100*r_[:,2].std(ddof=1)/sqrt(len(r_)):.2f})')
    else: pr(f'  threshold {th}: {len(r_)} bets')
for lab, f in (('last result', np.where(prevY==1,1.,-1.)), ('streak (signed)', np.clip(streak,-5,5).astype(float))):
    Xm = np.column_stack([lg(np.clip(mid,.01,.99)), f[E]]); mu2, sd2 = Xm.mean(0), Xm.std(0)+1e-9
    l1 = ll(pred(fit((Xm[:, :1]-mu2[:1])/sd2[:1], Y[E]), (Xm[:, :1]-mu2[:1])/sd2[:1]), Y[E]); w2 = fit((Xm-mu2)/sd2, Y[E]); l2 = ll(pred(w2, (Xm-mu2)/sd2), Y[E])
    NT[0] += 1; pr(f'  beyond the market price, {lab}: likelihood-ratio {2*len(E)*(l1-l2):.2f} (99% needs > 6.63), weight {w2[2]:+.3f}')
pr(f'\nTests counted: {NT[0]}; at the 99% level about {NT[0]*0.01:.1f} would look significant by luck alone (|z| > 2.58).')
open('out_amk_report.txt', 'w').write('\n'.join(out) + '\n')
# per-window CSV
with open('settlement_minus_target.csv', 'w') as w:
    w.write('ticker,close_utc,close_et,target,settlement,settlement_minus_target,result,period,z_vs_recent_volatility,opening_fair_value,kalshi_bid_at_open,kalshi_ask_at_open\n')
    for i, r in enumerate(R):
        cu = datetime.datetime.fromtimestamp(cl[i]/1000, UTC); ce = datetime.datetime.fromtimestamp((cl[i]-et_off[i])/1000, UTC)
        w.write(f"{r['t']},{cu:%Y-%m-%d %H:%M},{ce:%Y-%m-%d %H:%M},{K[i]:.2f},{A[i]:.2f},{D[i]:.2f},{'YES' if Y[i] else 'NO'},"
                f"{'Sep-Oct' if S[i]=='P' else 'recorded'},{Z[i]:.3f},{P0[i]:.3f},{r.get('bid_o','')},{r.get('ask_o','')}\n")
