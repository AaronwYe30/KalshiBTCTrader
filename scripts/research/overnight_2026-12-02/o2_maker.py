"""O2. Queue-aware maker (resting order) simulations on the recorded books, research E only.
Order joins the best bid of the chosen side at decision time t0; it reaches the book at t0 + 250 ms.
Queue ahead = that side's best-level size from the ticker message at/just before t0 when its price matches (else unknown).
Fill rules: touch  = first later taker trade at our price or through it (optimistic)
            queue  = after more than the queue ahead has traded at our price, or any trade through our price
            through= only a trade through our price (pessimistic)
P&L to settlement: win - price (maker fee 0; sensitivity with 0.0175*P*(1-P)). Unfilled = 0. One order per window.
M1 = H-005 maker version (model edge vs best bid >= theta at the 17 decision times).
M2 = first-90-second FADE (bid on the side against BRTI's 0-90 s move at 1:30 into the window), as in the other chat."""
import json, numpy as np, math
exec(open('m_train.py').read().split("out = {")[0])
Mo = json.load(open('m_model.json'))['models']; tick = F['tick']
B1 = np.load('brti1.npy'); b1 = dict(zip(B1[:,0].astype(np.int64).tolist(), B1[:,1].tolist()))
def mp(j, i):
    m = Mo[str(int(taus[j]))]; return float(pred(np.array(m['w']), ((X[j][[i]]-np.array(m['mu']))/np.array(m['sd'])))[0])
data = {}
for i in np.flatnonzero(te):
    d = np.load(f'mk/{tick[i]}.npz'); top, tr, tk = d['top'], d['trade'], d['tick']
    if not len(top) or not len(tr) or not len(tk): continue
    data[i] = (top[np.argsort(top[:,0], kind='stable')], tr[np.argsort(tr[:,0], kind='stable')], tk[np.argsort(tk[:,0], kind='stable')])
def book_at(top, t):
    q = np.searchsorted(top[:,0], t, side='right') - 1
    return (None, None) if q < 0 else (top[q,2]/1000, top[q,4]/1000)
def queue_ahead(tk, t, yes_side, price):
    q = np.searchsorted(tk[:,0], t, side='right') - 1
    for k in (q, q+1):                    # the message at/just before t, or the next one within 1.5 s
        if 0 <= k < len(tk) and abs(tk[k,0] - t) <= 1500:
            if yes_side and abs(tk[k,2] - price) < 1e-9: return tk[k,4]
            if not yes_side and abs(tk[k,3] - (1 - price)) < 1e-9: return tk[k,5]
    return None
def simulate(i, t0, yes_side, price, deadline, rule):
    top, tr, tk = data[i]; arrive = t0 + 250
    ahead = queue_ahead(tk, t0, yes_side, price)
    if rule == 'queue' and ahead is None: ahead = math.inf
    s = np.searchsorted(tr[:,0], arrive, side='right'); e = np.searchsorted(tr[:,0], deadline, side='right')
    done = 0.0
    for ts, rv, yp, cnt, ty in tr[s:e]:
        if yes_side:                      # our YES bid at `price` is hit by takers selling YES (taker_side no)
            if ty == 1: continue
            hit, through = yp <= price + 1e-9, yp < price - 1e-9
        else:                             # our NO bid at `price` (= YES ask 1-price) is hit by takers buying YES
            if ty == 0: continue
            hit, through = yp >= 1 - price - 1e-9, yp > 1 - price + 1e-9
        if not hit: continue
        if through or rule == 'touch': return True
        if rule == 'queue':
            done += cnt
            if done > ahead: return True
    return False
def summarize(label, orders):
    # orders: list of (i, yes_side, price, filled_by_rule dict)
    out = []
    for rule in ('touch', 'queue', 'through'):
        pl, plf, wins = [], [], []
        for i, ys, pr, fills in orders:
            if not fills[rule]: continue
            win = Y[i] if ys else 1 - Y[i]
            pl.append(win - pr); plf.append(win - pr - 0.0175*pr*(1-pr)); wins.append(win)
        n = len(orders); f = len(pl)
        allwin = np.mean([Y[i] if ys else 1-Y[i] for i, ys, pr, _ in orders]) if orders else float('nan')
        avgp = np.mean([pr for _, _, pr, _ in orders]) if orders else float('nan')
        if f > 1:
            mu = np.mean(pl); se = np.std(pl, ddof=1)/np.sqrt(f)
            out.append(f'    {rule:<7} filled {f:>3}/{n:<3} ({f/max(n,1):4.0%})  won when filled {np.mean(wins):.2f} (all orders {allwin:.2f}, avg price {avgp:.2f})  P&L/filled {100*mu:+6.2f}c (SE {100*se:4.1f}, t {mu/se:+.2f})  with maker fee {100*np.mean(plf):+6.2f}c')
        else:
            out.append(f'    {rule:<7} filled {f}/{n}')
    print(label); print('\n'.join(out))
RULES = ('touch', 'queue', 'through')
print('M1: H-005 maker version (join the best bid of the side the model favours), first signal per window')
for th in (0.03, 0.05, 0.08):
    for dl_name, dl in (('60 s', lambda t0, c: t0 + 60000), ('to 1 min left', lambda t0, c: c - 60000)):
        orders = []
        for i in data:
            top = data[i][0]
            for j, tau in enumerate(taus):
                if not G[j][i] or tau <= 60: continue
                t0 = cl[i] - tau*1000; b, a = book_at(top, t0)
                if b is None: continue
                p = mp(j, i); side = None
                if b >= 0 and p - b >= th: side, pr = True, b
                elif a >= 0 and (1-p) - (1-a) >= th: side, pr = False, 1 - a
                if side is None or not (0 < pr < 1): continue
                dline = min(dl(t0, cl[i]), cl[i] - 60000)
                orders.append((i, side, pr, {r: simulate(i, t0, side, pr, dline, r) for r in RULES})); break
        summarize(f'  theta {int(th*100)}c, cancel {dl_name}:', orders)
print('\nM2: first-90-second trend at 1:30 into the window; bid joining the best bid (FOLLOW = trend side, FADE = other side)')
for side_name in ('fade', 'follow'):
    for dl_name, D in (('60 s', 60000), ('5 min', 300000), ('to 1 min left', None)):
        for mvmin in (0, 50):
            orders = []
            for i in data:
                o = cl[i] - 900000; p0, p90 = b1.get(o), b1.get(o + 90000)
                if p0 is None or p90 is None or p90 == p0 or abs(p90 - p0) < mvmin: continue
                up = p90 > p0; buy_yes = up if side_name == 'follow' else not up
                t0 = o + 90000; b, a = book_at(data[i][0], t0)
                if b is None: continue
                pr = b if buy_yes else 1 - a
                if not (0 < pr < 1) or (buy_yes and b < 0) or ((not buy_yes) and a < 0): continue
                dline = cl[i] - 60000 if D is None else min(t0 + D, cl[i] - 60000)
                orders.append((i, buy_yes, pr, {r: simulate(i, t0, buy_yes, pr, dline, r) for r in RULES}))
            summarize(f'  {side_name:<6} cancel {dl_name:<13} move >= ${mvmin}:', orders)
