"""'Sell the lottery tickets': buy the near-certain side (priced >= 90c) with 5 or 10 minutes left, per market.
Research P (Sep 23-Oct 31): last trade at 600 / 300 s before close, ask assumed last + 0.2c. Recorded (Nov 29-Dec 2):
first time with 300-600 s left (and separately 600-900 s) that the favourite's real ask is in the bin, with a two-sided book and spread <= 2c; fill at the ask.
Fee rounded up for a 10-contract order. One bet per market. Holdout P never loaded."""
import json, os, math, numpy as np
SRC = os.path.expanduser('~/mnt/KalshiBTCTrader/data')
fee10 = lambda p: math.ceil(round(0.07 * 10 * p * (1 - p) * 100, 6)) / 100 / 10
BINS = [(0.90, 0.94), (0.94, 0.97), (0.97, 0.99), (0.99, 1.0)]
def summ(lab, rows):
    if not rows: print(f'  {lab:<34} n    0'); return
    r = np.array(rows, dtype=float); px, win, day = r[:, 0], r[:, 1], r[:, 2]; pnl = win - px - np.array([fee10(p) for p in px])
    exp_loss = np.sum(1 - px); loss = np.sum(1 - win)
    days = np.unique(day); rng = np.random.default_rng(1); bs = []
    for _ in range(3000):
        pick = rng.choice(days, len(days)); v = np.concatenate([pnl[day == d] for d in pick]); bs.append(v.mean())
    lo, hi = np.percentile(bs, [0.5, 99.5])
    print(f'  {lab:<34} n {len(r):>4}  paid {px.mean():.3f}  losses {int(loss):>2} (fair price implies {exp_loss:4.1f})  P&L/contract {100*pnl.mean():+.2f}c  99% day CI {100*lo:+.2f}..{100*hi:+.2f}')
# research P
lab = {}
for ln in open(f'{SRC}/derived/labels/KXBTC15M.jsonl'):
    r = json.loads(ln)
    if r['result'] in ('yes', 'no') and r.get('usable', True) and r['close_ms'] < 1793491200000:   # closes before 2026-11-01 UTC
        lab[r['ticker']] = (r['result'] == 'yes', r['close_ms'] // 86400000)
LT = {}
for ln in open(f'{SRC}/kalshi/checkpoint_trades/KXBTC15M.jsonl'):
    x = json.loads(ln)
    if x['ticker'] in lab and x.get('yes_price') is not None and x['offset_s'] in (600, 300): LT[(x['ticker'], x['offset_s'])] = float(x['yes_price'])
print('=== Sep 23 - Oct 31 (3,696 windows), last trade at the checkpoint, ask = last + 0.2c ===')
for off in (600, 300):
    for lo, hi in BINS:
        rows = []
        for t, (y, d) in lab.items():
            p = LT.get((t, off))
            if p is None: continue
            if lo <= p < hi: rows.append((min(p + 0.002, 0.999), y, d))
            elif lo <= 1 - p < hi: rows.append((min(1 - p + 0.002, 0.999), not y, d))
        summ(f'{off} s left, favourite {lo:.2f}-{hi:.2f}', rows)
# recorded
W = os.path.expanduser('~/work'); meta = json.load(open(f'{W}/meta_ds.json'))
print('=== Recorded Nov 29 - Dec 2 05:00 UTC, real ask, first entry in the time band ===')
for tl, th in ((600, 900), (300, 600)):
    for lo, hi in BINS:
        rows = []
        for t, m in meta.items():
            if m.get('result') not in ('yes', 'no'): continue
            top = np.load(f'{W}/mk/{t}.npz')['top']
            if not len(top): continue
            top = top[np.argsort(top[:, 0], kind='stable')]; left = (m['close'] - top[:, 0]) / 1000
            sel = np.flatnonzero((left > tl) & (left <= th))
            y = m['result'] == 'yes'
            for k in sel:
                ya = top[k, 4] / 1000; yb = top[k, 2] / 1000
                if not (yb > 0 and ya > 0 and ya - yb <= 0.02): continue        # two-sided book, normal spread only
                if ya > 0 and lo <= ya < hi: rows.append((ya, y, m['close'] // 86400000)); break
                if yb > 0 and lo <= 1 - yb < hi: rows.append((1 - yb, not y, m['close'] // 86400000)); break
        summ(f'{tl//60}-{th//60} min left, favourite {lo:.2f}-{hi:.2f}', rows)
