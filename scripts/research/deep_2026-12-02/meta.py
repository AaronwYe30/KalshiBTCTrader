import json, glob, datetime, sys
root = sys.argv[1]
mk = {}
def ms(s): return int(datetime.datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()*1000)
for f in sorted(glob.glob(root + '/meta/*.jsonl')):
    for ln in open(f):
        if '"market_snapshot"' not in ln: continue
        r = json.loads(ln); m = r.get('market') or {}
        t = m.get('ticker')
        if not t or not t.startswith('KXBTC15M'): continue
        if m.get('close_time', '') >= '2027-01-01': continue   # never Holdout E (D-038)
        d = mk.setdefault(t, {})
        d['open'] = ms(m['open_time']); d['close'] = ms(m['close_time'])
        if m.get('floor_strike') is not None: d['K'] = m['floor_strike']
        if m.get('result') in ('yes','no'): d['result'] = m['result']
        if m.get('expiration_value'): d['A'] = float(m['expiration_value'])
        d['vol'] = m.get('volume_fp')
json.dump(mk, open('markets.json','w'))
n = len(mk); s = sum(1 for d in mk.values() if 'result' in d); k = sum(1 for d in mk.values() if 'K' in d)
print('markets', n, 'settled', s, 'with K', k)
cl = sorted(d['close'] for d in mk.values() if 'result' in d)
print(datetime.datetime.utcfromtimestamp(cl[0]/1000), datetime.datetime.utcfromtimestamp(cl[-1]/1000))
