"""Extract every Coinbase BTC-USD trade from the spot recorder's ticker files: time, price, taker side, size."""
import json, glob, os, subprocess, sys, numpy as np, datetime
root = os.path.expanduser('~/mnt/KalshiBTCTrader/data/spot/raw'); out = []
now_h = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d/%H')
for f in sorted(glob.glob(f'{root}/2026-*/*/coinbase_ticker__*.zst')):
    if now_h in f: continue                                   # skip the hour still being written
    p = subprocess.Popen(['zstd', '-dc', f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for ln in p.stdout:
        try:
            m = json.loads(json.loads(ln)['raw'])
            if m.get('type') != 'ticker': continue
            t = datetime.datetime.fromisoformat(m['time'].replace('Z', '+00:00')).timestamp() * 1000
            px = float(m['price']); bb = float(m['best_bid']); ba = float(m['best_ask'])
            out.append((t, px, 1.0 if m['side'] == 'buy' else -1.0, float(m['last_size']), bb, ba))
        except Exception: pass
a = np.array(out); a = a[np.argsort(a[:, 0], kind='stable')]; np.save('cb_trades.npy', a)
buy = a[:, 2] > 0
print('trades', len(a), datetime.datetime.utcfromtimestamp(a[0,0]/1000), '->', datetime.datetime.utcfromtimestamp(a[-1,0]/1000))
print('side check: "buy" trades at price >= best ask: %.1f%%; "sell" trades at price <= best bid: %.1f%%' % (
    100*np.mean(a[buy,1] >= a[buy,5]), 100*np.mean(a[~buy,1] <= a[~buy,4])))
print('BTC volume: buy-taker %.0f, sell-taker %.0f' % (a[buy,3].sum(), a[~buy,3].sum()))
