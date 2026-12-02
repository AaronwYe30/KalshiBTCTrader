"""Extract compact per-hour CSVs from one raw hour directory (KXBTC15M + BRTI)."""
import json, sys, os, subprocess, glob
hdir, out = sys.argv[1], sys.argv[2]
tag = hdir.rstrip('/').split('/')[-2] + '_' + hdir.rstrip('/').split('/')[-1]
if hdir.rstrip('/').split('/')[-2] >= '2027-01-01': sys.exit('refused: Holdout E (January 2027) data; see D-038')
od = os.path.join(out, tag); 
if os.path.exists(od + '/DONE'): sys.exit(0)
os.makedirs(od, exist_ok=True)
def lines(pat):
    for f in sorted(glob.glob(os.path.join(hdir, pat))):
        p = subprocess.Popen(['zstd', '-dc', f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        yield from p.stdout
        p.wait()
with open(od + '/brti1.csv', 'w') as w:
    for ln in lines('cfbenchmarks_value__*.zst'):
        try:
            r = json.loads(ln); m = json.loads(r['raw'])['msg']; d = json.loads(m['data'])
            w.write(f"{d['time']},{d['value']},{r['recv_wall_ns']//1000000}\n")
        except Exception: pass
with open(od + '/brti5.csv', 'w') as w:
    for ln in lines('cfbenchmarks_value_5hz__*.zst'):
        try:
            r = json.loads(ln); m = json.loads(r['raw'])['msg']
            w.write(f"{m['source_ts_ms']},{m['value_usd']},{r['recv_wall_ns']//1000000}\n")
        except Exception: pass
with open(od + '/tick.csv', 'w') as w:
    for ln in lines('ticker__*.zst'):
        if 'KXBTC15M' not in ln: continue
        try:
            r = json.loads(ln); m = json.loads(r['raw'])['msg']
            w.write(f"{m['market_ticker']},{m['ts_ms']},{r['recv_wall_ns']//1000000},{m['yes_bid_dollars']},{m['yes_ask_dollars']},{m.get('yes_bid_size_fp') or 0},{m.get('yes_ask_size_fp') or 0},{m.get('volume_fp') or 0}\n")
        except Exception: pass
with open(od + '/trade.csv', 'w') as w:
    for ln in lines('trade__*.zst'):
        if 'KXBTC15M' not in ln: continue
        try:
            r = json.loads(ln); m = json.loads(r['raw'])['msg']
            w.write(f"{m['market_ticker']},{m['ts_ms']},{r['recv_wall_ns']//1000000},{m['yes_price_dollars']},{m['count_fp']},{1 if m['taker_side']=='yes' else 0}\n")
        except Exception: pass
with open(od + '/life.csv', 'w') as w:
    for ln in lines('lifecycle__*.zst'):
        if 'KXBTC15M' not in ln: continue
        try:
            r = json.loads(ln); m = json.loads(r['raw'])['msg']
            w.write(json.dumps({'recv_ms': r['recv_wall_ns']//1000000, **m}) + '\n')
        except Exception: pass
open(od + '/DONE', 'w').close()
