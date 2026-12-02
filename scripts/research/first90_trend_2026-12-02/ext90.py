"""For one raw file: KXBTC15M trades from open+90 s onward, and ticker quotes in [open+80 s, open+100 s]."""
import sys, json, subprocess, os
mk = json.load(open(os.path.expanduser('~/work/markets.json')))
op = {t: m['open'] for t, m in mk.items() if 'result' in m}
f, out = sys.argv[1], sys.argv[2]
kind = 'trade' if '/trade__' in f else 'tick'
p = subprocess.Popen(['zstd','-dc',f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
with open(out, 'w') as w:
    for ln in p.stdout:
        if 'KXBTC15M' not in ln: continue
        try: m = json.loads(json.loads(ln)['raw'])['msg']
        except Exception: continue
        t = m.get('market_ticker'); o = op.get(t)
        if o is None: continue
        ts = m['ts_ms']
        if kind == 'trade':
            if ts >= o + 90000:
                w.write(f"{t},{ts},{m['yes_price_dollars']},{m['count_fp']},{1 if m['taker_side']=='yes' else 0}\n")
        elif o + 80000 <= ts <= o + 100000:
            w.write(f"{t},{ts},{m['yes_bid_dollars']},{m['yes_ask_dollars']},{m.get('yes_bid_size_fp') or 0},{m.get('yes_ask_size_fp') or 0}\n")
