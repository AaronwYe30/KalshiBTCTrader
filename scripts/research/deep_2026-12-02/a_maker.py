"""A. Realized P&L of every recorded trade, held to settlement: taker vs maker, by price paid and time to close."""
from lib import *
rng = np.random.default_rng(7)
TTC = [(600,900),(300,600),(120,300),(60,120),(30,60),(10,30),(0,10)]
PB = [(0,.05),(.05,.20),(.20,.40),(.40,.60),(.60,.80),(.80,.95),(.95,1.0001)]
rows = []  # market idx, ttc bucket, price bucket (of taker's side), contracts, taker gross per contract, fee
mlist = [t for t in sorted(META) if META[t]['ntrade'] > 0]
for mi, t in enumerate(mlist):
    m = META[t]; d = load(t)['trade']
    d = d[(d[:,0] >= m['open']) & (d[:,0] < m['close'])]
    y = 1.0 if m['result'] == 'yes' else 0.0
    p = d[:,2]; c = d[:,3]; ty = d[:,4] == 1
    paid = np.where(ty, p, 1 - p)              # price the taker paid for the side bought
    win = np.where(ty, y, 1 - y)
    gross = win - paid                          # taker gross per contract
    ttc = (m['close'] - d[:,0]) / 1000
    tb = np.digitize(ttc, [10,30,60,120,300,600])
    pb = np.digitize(paid, [.05,.20,.40,.60,.80,.95])
    rows.append(np.column_stack([np.full(len(d), mi), tb, pb, c, gross, fee(paid)]))
R = np.concatenate(rows); nM = len(mlist)
print(f"trades {len(R):,}  contracts {R[:,3].sum():,.0f}  markets {nM}")
def stat(mask, label):
    r = R[mask]
    if len(r) == 0: return
    # per-market sums for cluster bootstrap
    cs = np.bincount(r[:,0].astype(int), weights=r[:,3], minlength=nM)
    gs = np.bincount(r[:,0].astype(int), weights=r[:,3]*r[:,4], minlength=nM)
    fs = np.bincount(r[:,0].astype(int), weights=r[:,3]*r[:,5], minlength=nM)
    g = gs.sum()/cs.sum(); f = fs.sum()/cs.sum()
    bs = []
    for _ in range(2000):
        i = rng.integers(0, nM, nM); bs.append(gs[i].sum()/max(cs[i].sum(),1e-9))
    lo, hi = np.percentile(bs, [0.5, 99.5])
    nmk = int((cs > 0).sum())
    flag = '  <-- maker side CI excludes 0' if (hi < 0 or lo > 0) else ''
    print(f"{label:<28} mk {nmk:>3} contr {cs.sum():>12,.0f}  taker gross {g*100:+6.2f}c [{lo*100:+6.2f},{hi*100:+6.2f}]  fee {f*100:4.2f}c  taker net {(g-f)*100:+6.2f}c  maker {(-g)*100:+6.2f}c{flag}")
stat(np.ones(len(R),bool), 'ALL')
print('\n-- by time to close (s)')
tl = ['600-900','300-600','120-300','60-120','30-60','10-30','0-10']
for k in range(7): stat(R[:,1] == 6-k, tl[k])
print('\n-- by price the taker paid')
pl = ['0-5c','5-20c','20-40c','40-60c','60-80c','80-95c','95-100c']
for k in range(7): stat(R[:,2] == k, pl[k])
print('\n-- last 60 s, by price the taker paid')
for k in range(7): stat((R[:,2] == k) & (R[:,1] <= 2), 'last60 ' + pl[k])
