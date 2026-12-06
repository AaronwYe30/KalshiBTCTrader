"""Re-run every KXBTC15M betting rule tested so far on ONE data set (2026-12-03, exploratory, read-only).

Windows closing 2026-09-23 -> the latest recorded settlement: Sep 23-Oct 31 (research P), Nov 1-28 (old Holdout P,
opened for exploration by D-039), Nov 29+ (recordings). Holdout E (January 2027) is never read.
Prices: Kalshi YES bid/ask at whole minutes into each window (1-minute candle closes Sep 23-Nov 28; recorded ticker
quotes from Nov 29). Buy at the ask (NO ask = 1 - YES bid); hold to settlement; one bet per window per rule.
P&L per contract after the taker fee for a 10-contract order (rounded up to the cent). KalshiBot rules (H-MAIN,
H-NL1, H-CS1) follow their HYPOTHESES.md text: ask + 1c slippage, 50/50 blend with the mid, >= 2c after exact fee.
Models are always out of sample: Sep-Oct by 5 date folds; Nov and Dec with models fit on Sep-Oct only (H-005: the
frozen file). Approximations: decisions only at whole minutes (0:05, 1:30 and the 90/30 s points are not available
in candles), H-CS1 checks every 60 s instead of 30 s. Exploratory: every rule and period below is a look; the number
of cells is printed so chance winners can be judged.

Run on the device VM from ~/work (needs nov/brti_all.npy and ext/*/ from the recorder extraction):
  python3 ~/mnt/KalshiBTCTrader/scripts/research/rerun_2026-12-03/rerun_all.py
"""
import json, glob, os, math, datetime, numpy as np
from collections import defaultdict
from zoneinfo import ZoneInfo

W = os.path.expanduser('~/work'); REPO = os.path.expanduser('~/mnt/KalshiBTCTrader'); KB = os.path.expanduser('~/mnt/KalshiBot')
UTC = datetime.timezone.utc; ET = ZoneInfo('America/New_York')
ms = lambda y, m, d: int(datetime.datetime(y, m, d, tzinfo=UTC).timestamp() * 1000)
P0, P1, P2, STOP = ms(2026, 9, 23), ms(2026, 11, 1), ms(2026, 11, 29), ms(2027, 1, 1)
PNAME = ['Sep23-Oct31', 'Nov1-28', 'Nov29-Dec3 (rec)', 'Backfill launch-Sep22']
BF = f'{REPO}/data/derived/backfill/backfill.jsonl'      # backfill.py cache (closes before Sep 23), if downloaded
BFB = f'{W}/backfill_brti.npy'                            # optional 1 Hz BRTI for the backfill (from data/cf)

# ------------------------------------------------------------------ BRTI 1 Hz
parts = [np.load(f'{W}/nov/brti_all.npy')] + ([np.load(BFB)] if os.path.exists(BFB) else [])
for f in sorted(glob.glob(f'{W}/ext/*/brti1.csv')):
    try:
        x = np.loadtxt(f, delimiter=',', ndmin=2, usecols=(0, 1))
        if x.size: parts.append(x)
    except Exception as e:  # noqa: BLE001
        print('skip', f, e)
a = np.concatenate(parts); del parts; a = a[(a[:, 0] % 1000 == 0) & (a[:, 0] < STOP)]   # memory: ~31M seconds with the backfill
a = a[np.argsort(a[:, 0], kind='stable')]; a = a[np.concatenate([[True], np.diff(a[:, 0]) != 0])]   # sorted: keep the first of equal times
TS = a[:, 0].astype(np.int64); VS = a[:, 1].copy(); del a
print('BRTI', len(TS), datetime.datetime.fromtimestamp(TS[0] / 1000, UTC), '->', datetime.datetime.fromtimestamp(TS[-1] / 1000, UTC))

def exact(t):
    k = np.clip(np.searchsorted(TS, t), 0, len(TS) - 1); return np.where(TS[k] == t, VS[k], np.nan)

def val(t):
    k = np.searchsorted(TS, t, side='right') - 1; kk = np.maximum(k, 0)
    return VS[kk], np.where(k >= 0, t - TS[kk], 10**12)

# ------------------------------------------------------------------ markets
mk = {}
for ln in open(f'{REPO}/data/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] in ('yes', 'no') and r.get('usable', True) and P0 <= r['close_ms'] < STOP:
        mk[r['ticker']] = dict(cl=r['close_ms'], K=float(r['target']), y=r['result'] == 'yes', A=float(r['official_value']), src='labels')
n_bf = 0
if os.path.exists(BF):
    for ln in open(BF):
        if not ln.startswith('{"k": "markets|KXBTC15M|0|'): continue
        for m in json.loads(ln)['v']:
            c_ = int(datetime.datetime.fromisoformat(m['close_time'].replace('Z', '+00:00')).timestamp() * 1000)
            if c_ >= P0 or m['result'] not in ('yes', 'no') or m.get('floor_strike') is None or m['ticker'] in mk: continue
            try: A_ = float(m.get('expiration_value'))
            except (TypeError, ValueError): A_ = float('nan')
            mk[m['ticker']] = dict(cl=c_, K=float(m['floor_strike']), y=m['result'] == 'yes', A=A_, src='backfill'); n_bf += 1
life = [json.loads(l) for f in sorted(glob.glob(f'{W}/ext/*/life.csv')) for l in open(f) if l.strip()]
close_of = {r['market_ticker']: r['close_ts'] * 1000 for r in life if r.get('event_type') == 'created'}
strike = {r['market_ticker']: float(r['floor_strike']) for r in life if r.get('event_type') == 'metadata_updated' and r.get('floor_strike') is not None}
det = {r['market_ticker']: (r['result'], r['determination_ts']) for r in life if r.get('event_type') == 'determined'}
n_rec = agree = 0
for t, (res, dts) in det.items():
    if t in mk or res not in ('yes', 'no') or t not in strike: continue
    cl = close_of.get(t, (dts - dts % 900) * 1000)
    if not (P0 <= cl < STOP): continue
    v = exact(cl - 60000 + 1000 * np.arange(60))
    A = math.floor(v.mean() * 100 + 0.5) / 100 if np.isfinite(v).all() else float('nan')
    mk[t] = dict(cl=cl, K=strike[t], y=res == 'yes', A=A, src='rec'); n_rec += 1
    agree += int(A == A and (A >= strike[t]) == (res == 'yes'))
tick = sorted(mk, key=lambda t: mk[t]['cl']); N = len(tick); idx = {t: i for i, t in enumerate(tick)}
cl = np.array([mk[t]['cl'] for t in tick], np.int64); K = np.array([mk[t]['K'] for t in tick]); Y = np.array([mk[t]['y'] for t in tick], float)
AV = np.array([mk[t]['A'] for t in tick]); per = np.where(cl < P0, 3, np.where(cl < P1, 0, np.where(cl < P2, 1, 2))); day = cl // 86400000
prev = np.zeros(N)
for i in range(1, N):
    if cl[i] - cl[i - 1] == 900000: prev[i] = 1.0 if Y[i - 1] else -1.0
print(f'windows {N} (labels {N - n_rec - n_bf}, recorded {n_rec}, backfill {n_bf}; recorded result = our BRTI settlement in {agree}/{n_rec})')

# ------------------------------------------------------------------ Kalshi YES bid/ask at whole minutes (m = 1..14)
Q = np.full((N, 15, 2), np.nan)
for ln in __import__('itertools').chain(open(f'{REPO}/data/derived/candles/btc15m_sep_nov.jsonl'), open(BF) if os.path.exists(BF) else []):
    if not ln.startswith('{"k": "candles|'): continue
    r = json.loads(ln); t = r['k'].split('|')[1]
    if t not in idx or (mk[t]['src'] == 'rec' or cl[idx[t]] >= P2): continue   # recorded days keep their exact quotes
    i = idx[t]; T0 = cl[i] // 1000 - 900
    for c in r['v']:
        if c[0] is None or (c[0] - T0) % 60: continue
        m = (c[0] - T0) // 60
        if 1 <= m <= 14 and c[1] is not None and c[2] is not None: Q[i, m] = (float(c[1]), float(c[2]))
TK = defaultdict(list)
for f in sorted(glob.glob(f'{W}/ext/*/tick.csv')):
    for ln in open(f):
        p = ln.split(',')
        if p[0] in idx and mk[p[0]]['src'] == 'rec' or (p[0] in idx and cl[idx[p[0]]] >= P2): TK[p[0]].append((int(p[1]), float(p[3]), float(p[4])))
for t, rows in TK.items():
    i = idx[t]; rows.sort(); ts = np.array([r[0] for r in rows])
    for m in range(1, 15):
        tm = cl[i] - 900000 + 60000 * m; k = np.searchsorted(ts, tm, side='right') - 1
        if k >= 0 and tm - ts[k] <= 30000 and np.isnan(Q[i, m, 0]): Q[i, m] = (rows[k][1], rows[k][2])
haveq = np.isfinite(Q[:, 1:, 0]).any(1)
print('windows with quotes:', {PNAME[p]: int((haveq & (per == p)).sum()) for p in range(4)}, 'of', {PNAME[p]: int((per == p).sum()) for p in range(4)})

def asks(i, m):
    b, k = Q[i, m]
    ya = k if (k == k and 0 < k < 1) else np.nan
    na = 1 - b if (b == b and 0 < b < 1) else np.nan
    return ya, na, (k - b if (b == b and k == k) else np.nan), b, k

# ------------------------------------------------------------------ features (identical to kbot.research.h005.features)
d1 = np.diff(VS); ok1 = np.diff(TS) == 1000; d1[~ok1] = 0
c1 = np.concatenate([[0], np.cumsum(d1)]); d1 *= d1; c2 = np.concatenate([[0], np.cumsum(d1)]); del d1
cn = np.concatenate([[0], np.cumsum(ok1, dtype=np.int32)]); del ok1
def sig(t, w):
    j = np.searchsorted(TS, t, side='right') - 1; i = np.minimum(np.searchsorted(TS, t - w * 1000, side='left'), j)
    n = cn[j] - cn[i]; s1 = c1[j] - c1[i]; s2 = c2[j] - c2[i]
    return np.sqrt(np.maximum((s2 - s1 * s1 / np.maximum(n, 1)) / np.maximum(n - 1, 1), 1e-6)), n
FC = {}
def features(tau):
    if tau in FC: return FC[tau]
    t = cl - tau * 1000; S, age = val(t); s15, n15 = sig(t, 900); s60, n60 = sig(t, 3600)
    if tau > 60:
        z = (S - K + 0.005) / (s15 * np.sqrt(tau - 40))
    else:
        kk = np.arange(60); wt = cl[:, None] - 60000 + 1000 * kk[None, :]
        wv, _ = val(wt.ravel()); wv = wv.reshape(wt.shape); known = wt <= t[:, None]
        d = np.maximum(0, (wt - t[:, None]) / 1000.0); npub = known.sum(1); mean = ((known * wv).sum(1) + (60 - npub) * S) / 60
        sd = s15 * np.sqrt(((~known) * d * (2 * (60 - kk[None, :]) - 1)).sum(1)) / 60
        z = (mean - K + 0.005) / np.maximum(sd, 1e-9)
    f = {'z': np.clip(z, -8, 8)}
    for h in (10, 30, 60, 300, 900, 3600):
        Sh, _ = val(t - h * 1000); f[f'r{h}'] = np.clip((S - Sh) / (s15 * np.sqrt(h)), -6, 6)
    So, _ = val(cl - 900000)
    f['since_open'] = np.clip((S - So) / (s15 * np.sqrt(max(900 - tau, 1))), -6, 6) if tau < 900 else np.zeros(N)
    f['open_gap'] = np.clip((So - K) / (s15 * np.sqrt(860)), -6, 6)
    f['vol_ratio'] = np.log(s15 / s60); f['vol'] = np.log(s15)
    hr = ((cl - tau * 1000) // 3600000) % 24
    f['hs'] = np.sin(2 * np.pi * hr / 24); f['hc'] = np.cos(2 * np.pi * hr / 24); f['prev'] = prev
    good = (age <= 5000) & (n15 >= 600) & (n60 >= 2400)
    FC[tau] = (f, good, S, s15); return FC[tau]

def fit(Z, y, lam):
    Xb = np.column_stack([np.ones(len(Z)), Z]); w = np.zeros(Xb.shape[1]); R = lam * np.eye(len(w)); R[0, 0] = 0
    for _ in range(60):
        p = 1 / (1 + np.exp(-Xb @ w)); g = Xb.T @ (p - y) + R @ w; H = (Xb * (p * (1 - p))[:, None]).T @ Xb + R
        st = np.linalg.solve(H, g); w -= st
        if np.abs(st).max() < 1e-9: break
    return w
pred = lambda w, Z: 1 / (1 + np.exp(-np.clip(np.column_stack([np.ones(len(Z)), Z]) @ w, -30, 30)))

def model_probs(tau, names, lam, frozen=None):
    """Sep-Oct: 5 date folds; Nov+: frozen file if given, else fit on all Sep-Oct."""
    f, good, S, _ = features(tau); X = np.stack([f[n] for n in names], 1); p = np.full(N, np.nan)
    Pi = np.flatnonzero((per == 0) & good)
    for fo in np.array_split(Pi, 5):
        tr = np.setdiff1d(Pi, fo); mu = X[tr].mean(0); sd = X[tr].std(0); sd[sd < 1e-9] = 1
        p[fo] = pred(fit((X[tr] - mu) / sd, Y[tr], lam), (X[fo] - mu) / sd)
    later = np.flatnonzero((per > 0) & good)
    if frozen is not None:
        w, mu, sd = np.array(frozen['w']), np.array(frozen['mu']), np.array(frozen['sd'])
    else:
        mu = X[Pi].mean(0); sd = X[Pi].std(0); sd[sd < 1e-9] = 1; w = fit((X[Pi] - mu) / sd, Y[Pi], lam)
    p[later] = pred(w, (X[later] - mu) / sd)
    return p

# ------------------------------------------------------------------ fees, bets
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 9)) / 100 / 10
feex = lambda p: 0.07 * p * (1 - p)
RULES = []   # (name, description, list of (i, side, px))
def bet(i, side, px): return (i, side, px)

def rule_simple(name, desc, ms_, choose):
    out = []
    for i in range(N):
        for m in ms_:
            ya, na, sp, b, k = asks(i, m); c = choose(i, m, ya, na, sp)
            if c: out.append(bet(i, *c)); break
    RULES.append((name, desc, out))

def fav(lo, hi, maxsp=0.05):
    def f(i, m, ya, na, sp):
        if not (sp == sp and sp <= maxsp): return None
        for side, a_ in (('Y', ya), ('N', na)):
            if a_ == a_ and lo <= a_ < hi: return (side, a_)
    return f
rule_simple('FAV90 first 5-10 min left', 'buy the >=90c side the first minute it appears with 10..5 min left (spread <=2c)', range(5, 11), fav(.90, 1.0, .02))
rule_simple('FAV90 at 10 min left', 'buy the side priced 90-99.9c with exactly 10 min left', [5], fav(.90, 1.0))
rule_simple('FAV90 at 5 min left', 'same, 5 min left', [10], fav(.90, 1.0))
rule_simple('FAV90 at 2 min left', 'same, 2 min left', [13], fav(.90, 1.0))
rule_simple('FAV90 at 1 min left', 'same, 1 min left', [14], fav(.90, 1.0))
rule_simple('FAV80-95 at 2 min left', 'buy the side priced 80-95c with 2 min left', [13], fav(.80, .95))
rule_simple('FAV80-95 at 1 min left', 'same, 1 min left', [14], fav(.80, .95))
rule_simple('LONGSHOT 2-10c at 10 min left', 'buy the side priced 2-10c with 10 min left', [5], fav(.02, .10))
rule_simple('LONGSHOT 2-10c at 5 min left', 'same, 5 min left', [10], fav(.02, .10))
rule_simple('Always YES at 1:00', 'buy YES at the ask 1 min into every window', [1], lambda i, m, ya, na, sp: ('Y', ya) if ya == ya else None)
rule_simple('Always NO at 1:00', 'buy NO at the ask 1 min into every window', [1], lambda i, m, ya, na, sp: ('N', na) if na == na else None)
wd = np.array([datetime.datetime.fromtimestamp((c - 900000) / 1000, ET).weekday() for c in cl])
rule_simple('Saturday YES at 1:00', 'buy YES 1 min in, Saturday (ET) windows only', [1], lambda i, m, ya, na, sp: ('Y', ya) if wd[i] == 5 and ya == ya else None)
rule_simple('Friday NO at 1:00', 'buy NO 1 min in, Friday (ET) windows only', [1], lambda i, m, ya, na, sp: ('N', na) if wd[i] == 4 and na == na else None)
hr_et = np.array([datetime.datetime.fromtimestamp((c - 300000) / 1000, ET).hour for c in cl])
def und(i, m, ya, na, sp):
    if not (16 <= hr_et[i] < 20): return None
    for side, a_ in (('Y', ya), ('N', na)):
        if a_ == a_ and .02 <= a_ < .5: return (side, a_)
rule_simple('4-8pm ET underdog at 5 min left', 'buy the side under 50c with 5 min left, 4-8 pm ET only', [10], und)

def rule_model(name, desc, ms_, P, theta):
    out = []
    for i in range(N):
        for m in ms_:
            p = P[m][i]
            if p != p: continue
            ya, na, sp, b, k = asks(i, m)
            if ya == ya and p - ya - feex(ya) >= theta: out.append(bet(i, 'Y', ya)); break
            if na == na and (1 - p) - na - feex(na) >= theta: out.append(bet(i, 'N', na)); break
    RULES.append((name, desc, out))
from math import erf
P0m = {m: np.where(features(900 - 60 * m)[1], 0.5 * (1 + np.vectorize(erf)(features(900 - 60 * m)[0]['z'] / math.sqrt(2))), np.nan) for m in (5, 10, 13, 14)}
rule_model('Model 0 edge >=3c (H-001 as a bet)', 'Model 0 prob - ask - fee >= 3c at 10/5/2/1 min left, first trigger', [5, 10, 13, 14], P0m, .03)
rule_model('Model 0 edge >=5c', 'same, 5c', [5, 10, 13, 14], P0m, .05)
FZ = json.load(open(f'{REPO}/data/derived/h005/frozen_model_20261202.json')); FN = FZ['features']
PH = {m: model_probs(900 - 60 * m, FN, FZ['models'][str(900 - 60 * m)]['lam'], FZ['models'][str(900 - 60 * m)]) for m in range(1, 15)}
rule_model('H-005 direction model >=5c', 'frozen direction model prob - ask - fee >= 5c at whole minutes 1:00..14:00, first trigger', range(1, 15), PH, .05)
rule_model('H-005 direction model >=10c', 'same, 10c', range(1, 15), PH, .10)

DEP = json.load(open(f'{KB}/research/direction_model.json')); DMN = json.load(open(f'{KB}/research/direction_model_minutes.json'))
PK = {m: model_probs(900 - 60 * m, DEP['names'], DEP['models'][str(900 - 60 * m)]['lam']) for m in (1, 5, 10)}
PKm = {m: model_probs(900 - 60 * m, DMN['names'], DMN['models'][str(900 - 60 * m)]['lam']) for m in range(1, 14)}
def kb_pick(i, m, pm):
    ya, na, sp, b, k = asks(i, m)
    if not (b == b and k == k and 0 < b < k < 1) or pm != pm: return None
    pf = 0.5 * (b + k) / 2 + 0.5 * pm; best = None
    for side, p_, a_ in (('Y', pf, ya), ('N', 1 - pf, na)):
        if a_ != a_: continue
        px = min(round(a_ + 0.01, 4), .99); c = px + feex(px)
        if p_ - c >= 0.02:
            kel = (p_ - c) / (1 - c)
            if best is None or kel > best[2]: best = (side, px, kel)
    return best
def kb_rule(name, desc, near):
    out = []
    for i in range(N):
        for m in (1, 5, 10):
            S = features(900 - 60 * m)[2][i]
            if near is not None and ((abs(S - K[i]) < 12) != near): continue
            bb = kb_pick(i, m, PK[m][i])
            if bb: out.append(bet(i, bb[0], bb[1])); break
    RULES.append((name, desc, out))
kb_rule('KalshiBot H-MAIN (main bot rule)', '1:00/5:00/10:00, 50/50 model+mid, >=2c after ask+1c+fee, BTC >= $12 from target', False)
kb_rule('KalshiBot H-NL1 (near the line)', 'same, but BTC within $12 of target', True)
out = []
for i in range(N):
    watch = None
    for m in range(1, 14):
        pm = PKm[m][i]
        if pm != pm: continue
        if watch is not None:
            pw = pm if watch == 'Y' else 1 - pm
            if pw < 0.60: watch = None
            else:
                S = features(900 - 60 * m)[2][i]; bb = kb_pick(i, m, pm)
                if abs(S - K[i]) >= 12 and bb and bb[0] == watch: out.append(bet(i, bb[0], bb[1])); break
        if watch is None and m in (1, 5, 10):
            if pm >= 0.70: watch = 'Y'
            elif pm <= 0.30: watch = 'N'
RULES.append(('KalshiBot H-CS1 (confident strike)', 'watch a side after model >=70% at 1/5/10 min; buy when blended price beats ask+1c+fee by 2c (60 s checks)', out))

So, ageo = val(cl - 900000); S2 = features(780)[2]; bok = (ageo <= 5000) & features(780)[1]
def first2(follow):
    def f(i, m, ya, na, sp):
        dd = S2[i] - So[i]
        if not bok[i] or abs(dd) < 50: return None
        up = dd > 0 if follow else dd < 0
        return ('Y', ya) if up and ya == ya else (('N', na) if (not up) and na == na else None)
    return f
rule_simple('First 2 min move >=$50: follow', 'BTC moved >= $50 in the first 2 min: buy that direction at 2:00', [2], first2(True))
rule_simple('First 2 min move >=$50: fade', 'same, buy the opposite direction', [2], first2(False))
rule_simple('Repeat last window', 'buy the side that won the previous window, at 1:00', [1], lambda i, m, ya, na, sp: (('Y', ya) if prev[i] > 0 and ya == ya else (('N', na) if prev[i] < 0 and na == na else None)))
rule_simple('Reverse last window', 'buy the side that lost the previous window, at 1:00', [1], lambda i, m, ya, na, sp: (('N', na) if prev[i] > 0 and na == na else (('Y', ya) if prev[i] < 0 and ya == ya else None)))
s15o = features(900)[3]
zprev = np.full(N, np.nan)
for i in range(1, N):
    if cl[i] - cl[i - 1] == 900000 and AV[i - 1] == AV[i - 1] and features(900)[1][i - 1]: zprev[i] = (AV[i - 1] - K[i - 1]) / (s15o[i - 1] * math.sqrt(860))
rule_simple('Bounce after a big move (|z|>=3)', 'previous window settled >= 3 SD from its target: buy the opposite side at 1:00', [1],
            lambda i, m, ya, na, sp: (('N', na) if zprev[i] >= 3 and na == na else (('Y', ya) if zprev[i] <= -3 and ya == ya else None)))
mstart = np.array([ms(datetime.datetime.fromtimestamp(t / 1000, UTC).year, datetime.datetime.fromtimestamp(t / 1000, UTC).month, 1) for t in TS[::3600]])
cm = np.empty_like(VS)   # running minimum since the 1st of the month (UTC), month by month (exact calendar months)
_y0 = datetime.datetime.fromtimestamp(TS[0] / 1000, UTC); _y1 = datetime.datetime.fromtimestamp(TS[-1] / 1000, UTC)
_b, _y, _m = [], _y0.year, _y0.month
while (_y, _m) <= (_y1.year, _y1.month):
    _b.append(ms(_y, _m, 1)); _y, _m = _y + (_m == 12), _m % 12 + 1
_b.append(ms(_y, _m, 1)); _cut = np.searchsorted(TS, _b, side='left')
for _a, _e in zip(_cut[:-1], _cut[1:]):
    if _e > _a: cm[_a:_e] = np.minimum.accumulate(VS[_a:_e])
kopen = np.searchsorted(TS, cl - 900000, side='left') - 1; low = cm[np.maximum(kopen, 0)]
mon0 = np.array([ms(datetime.datetime.fromtimestamp(c / 1000, UTC).year, datetime.datetime.fromtimestamp(c / 1000, UTC).month, 1) for c in cl])
low = np.where(bok & (TS[0] <= mon0), low, np.nan)
rule_simple('Target within $100 of the month low: YES', "the 'floor' idea: buy YES at 1:00 when the target is $0-100 above the month's low so far", [1],
            lambda i, m, ya, na, sp: ('Y', ya) if 0 <= K[i] - low[i] <= 100 and ya == ya else None)
def event(follow):
    def f(i, m, ya, na, sp):
        fz, good, S, s15 = features(900 - 60 * m)
        if not good[i]: return None
        mv = S[i] - val(np.array([cl[i] - (900 - 60 * m) * 1000 - 300000]))[0][0]
        if abs(mv) <= 2 * s15[i] * math.sqrt(300): return None
        up = mv > 0 if follow else mv < 0
        return ('Y', ya) if up and ya == ya else (('N', na) if (not up) and na == na else None)
    return f
rule_simple('5-min move > 2 SD: follow', 'first minute (6:00..13:00) BTC moved > 2 SD in 5 min: buy that direction', range(6, 14), event(True))
rule_simple('5-min move > 2 SD: fade', 'same, buy the opposite direction', range(6, 14), event(False))

# ------------------------------------------------------------------ score
def boot_se(v, g, n=2000, seed=7):
    by = defaultdict(lambda: [0.0, 0]); 
    for x, d in zip(v, g): by[d][0] += x; by[d][1] += 1
    s = np.array(list(by.values())); k = len(s)
    if k < 2: return float('nan')
    rng = np.random.default_rng(seed); pick = rng.integers(0, k, (n, k)); tot = s[pick].sum(1)
    return float((tot[:, 0] / tot[:, 1]).std(ddof=1))
lines = []; summary = []
hdr = f"  {'period':<17} {'bets':>5} {'price':>6} {'won':>6} {'z':>6} {'c/contract':>10} {'SE':>5} {'t':>6} {'$ at 1/bet':>10}"
for name, desc, bets in RULES:
    lines.append(f'\n{name}: {desc}'); lines.append(hdr); row = {'name': name}
    for p in (3, 0, 1, 2, 4):
        b = [x for x in bets if (per[x[0]] == p or p == 4)]
        if not b:
            if p != 3 or n_bf: lines.append(f"  {(PNAME + ['ALL'])[p]:<17} {0:>5}")
            row[p] = None; continue
        px = np.array([x[2] for x in b]); win = np.array([Y[x[0]] if x[1] == 'Y' else 1 - Y[x[0]] for x in b])
        pnl = win - px - np.array([fee10(q) for q in px]); g = [day[x[0]] for x in b]
        se = boot_se(pnl, g); mu = pnl.mean(); t = mu / se if se == se and se > 0 else float('nan')
        z = (win.sum() - px.sum()) / math.sqrt(max((px * (1 - px)).sum(), 1e-9))
        lines.append(f"  {(PNAME + ['ALL'])[p][:17]:<17} {len(b):>5} {px.mean():6.3f} {win.mean():6.3f} {z:+6.2f} {100*mu:+10.2f} {100*se:5.2f} {t:+6.2f} {pnl.sum():+10.2f}")
        row[p] = dict(n=len(b), c=100 * mu, t=t, usd=pnl.sum())
    summary.append(row)
NP = 4 if n_bf else 3
lines.append(f'\n{len(RULES)} rules x {NP} periods = {NP*len(RULES)} period cells (+ {len(RULES)} totals). At |t| > 2 about 5% of cells pass by chance.')
lines.append('\nRULES THAT MADE MONEY OVER ALL DATA (after fees), best first:')
PER = (3, 0, 1, 2) if n_bf else (0, 1, 2)
for r in sorted([r for r in summary if r[4] and r[4]['usd'] > 0], key=lambda r: -r[4]['c']):
    pos = sum(1 for p in PER if r[p] and r[p]['c'] > 0); have = sum(1 for p in PER if r[p])
    lines.append(f"  {r['name']:<40} {r[4]['n']:>5} bets  {r[4]['c']:+6.2f}c/contract (t {r[4]['t']:+.2f})  ${r[4]['usd']:+.2f} at 1 contract/bet  "
                 f"positive in {pos}/{have} periods: " + ' | '.join(f"{PNAME[p].split(' ')[0]} {r[p]['c']:+.2f}c n{r[p]['n']}" if r[p] else f"{PNAME[p].split(' ')[0]} -" for p in PER))
lines.append('\nRULES POSITIVE IN EVERY PERIOD:')
for r in summary:
    if all(r[p] and r[p]['c'] > 0 for p in PER): lines.append(f"  {r['name']}")
if n_bf:   # the test fixed before the backfill was downloaded (SPEC 7.8, D-041)
    lines.append('\nPRE-REGISTERED BACKFILL TEST (D-041): >= 90c favourite at exactly 10 min left, closes before 2026-09-23; PASS = P&L > 0 and day-clustered t >= 2.58')
    for r in summary:
        if r['name'] == 'FAV90 at 10 min left':
            b = r[3]
            lines.append(f"  {b['n']} bets, {b['c']:+.2f}c/contract, t {b['t']:+.2f} -> {'PASS' if b['c'] > 0 and b['t'] >= 2.58 else 'FAIL'}" if b else '  no bets')
    lines.append('PRE-REGISTERED BACKFILL CHECK (D-042): H-005 at whole minutes, frozen model, 5c; PASS = >= 500 bets and 99% day-block CI above 0')
    for r in summary:
        if r['name'] == 'H-005 direction model >=5c':
            b = r[3]
            lo = b['c'] - 2.576 * b['c'] / b['t'] if b and b['t'] == b['t'] and b['t'] != 0 else float('nan')
            lines.append(f"  {b['n']} bets, {b['c']:+.2f}c/contract, 99% CI lower bound {lo:+.2f}c -> {'PASS' if b['n'] >= 500 and lo > 0 else 'FAIL'}" if b else '  no bets (BRTI for the backfill missing?)')
    PEN = 0.0031   # mean ask gap archive vs our recording (candle_check 2026-12-04); proposed margin, pending the owner
    def shifted(name):
        for nm, _, bets in RULES:
            if nm != name: continue
            b = [x for x in bets if per[x[0]] == 3]
            if not b: return None
            px = np.array([x[2] for x in b]) + PEN; win = np.array([Y[x[0]] if x[1] == 'Y' else 1 - Y[x[0]] for x in b])
            pnl = win - px - np.array([fee10(q) for q in px]); se = boot_se(pnl, [day[x[0]] for x in b]); mu = pnl.mean()
            return len(b), 100 * mu, mu / se, 100 * se
    lines.append(f'\nSAME TWO TESTS WITH EVERY BACKFILL PRICE RAISED BY {100 * PEN:.2f}c (archive-check margin, SPEC 7.8; proposed, pending the owner)')
    r = shifted('FAV90 at 10 min left')
    lines.append(f"  D-041: {r[0]} bets, {r[1]:+.2f}c/contract, t {r[2]:+.2f} -> {'PASS' if r[1] > 0 and r[2] >= 2.58 else 'FAIL'}" if r else '  D-041: no bets')
    r = shifted('H-005 direction model >=5c')
    lines.append(f"  D-042: {r[0]} bets, {r[1]:+.2f}c/contract, 99% CI lower bound {r[1] - 2.576 * r[3]:+.2f}c -> {'PASS' if r[0] >= 500 and r[1] - 2.576 * r[3] > 0 else 'FAIL'}" if r else '  D-042: no bets')
out_txt = '\n'.join(lines); print(out_txt)
os.makedirs(f'{REPO}/docs/research/rerun_2026-12-03', exist_ok=True)
open(f'{REPO}/docs/research/rerun_2026-12-03/' + ('rerun_report_backfill_2026-12-04.txt' if n_bf else 'rerun_report.txt'), 'w').write(
    f"rerun_all.py run {datetime.datetime.now(UTC).isoformat()[:19]}Z; windows {N} (backfill {n_bf}); recorded results matching our BRTI settlement {agree}/{n_rec}\n" + out_txt + '\n')

# ------------------------------------------------------------------ DUMP=1: per-window base data and every rule's bets (dig_2026-12-04)
if os.environ.get('DUMP'):
    Sm = np.full((N, 15), np.nan); Vm = np.full((N, 15), np.nan)
    for m in range(1, 15):
        t_ = cl - (900 - 60 * m) * 1000; S_, age_ = val(t_); s_, n_ = sig(t_, 900)
        Sm[:, m] = np.where(age_ <= 5000, S_, np.nan); Vm[:, m] = np.where(n_ >= 600, s_, np.nan)
    np.savez(f'{W}/dig_base.npz', Q=Q, cl=cl, Y=Y, K=K, per=per, AV=AV, Sm=Sm, Vm=Vm, tick=np.array(tick))
    json.dump({nm: [[int(cl[i]), sd, float(px), int(Y[i] if sd == 'Y' else 1 - Y[i])] for i, sd, px in bets] for nm, _, bets in RULES},
              open(f'{W}/bets_all.json', 'w'))
    print('dumped', f'{W}/dig_base.npz', f'{W}/bets_all.json')

