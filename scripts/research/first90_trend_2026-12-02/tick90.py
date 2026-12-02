import sys, json, subprocess
mk = json.load(open('markets.json'))
tgt = {t: m['open'] + 90000 for t, m in mk.items() if 'result' in m}
best = {}
for f in sys.argv[1:]:
    p = subprocess.Popen(['zstd','-dc',f], stdout=subprocess.PIPE, text=True)
    for ln in p.stdout:
        if 'KXBTC15M' not in ln: continue
        try: m = json.loads(json.loads(ln)['raw'])['msg']
        except Exception: continue
        t = m.get('market_ticker'); 
        if t not in tgt: continue
        ts = m['ts_ms']
        if ts <= tgt[t] and (t not in best or ts >= best[t][0]):
            best[t] = (ts, m['yes_bid_dollars'], m['yes_ask_dollars'])
for t, v in best.items(): print(t, *v)
