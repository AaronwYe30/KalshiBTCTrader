import json, os, numpy as np, collections
hours = [l.strip() for l in open('hours_closed.txt')]
mk = json.load(open('markets.json'))
keep = {t for t,d in mk.items() if 'result' in d and 'K' in d}
tid = {t:i for i,t in enumerate(sorted(mk))}
chunks = [(0,18),(17,36),(35,54),(53,71)]
def chunk_of(i): return (0,18) if i < 18 else (17,36) if i < 36 else (35,54) if i < 54 else (53,71)
mids = {c: {v:k for k,v in json.load(open(f'top/mids_{c[0]}_{c[1]}.json')).items()} for c in chunks}
os.makedirs('mk', exist_ok=True)
acc = collections.defaultdict(lambda: collections.defaultdict(list))
b1 = []; b5 = []
for i,h in enumerate(hours):
    d = 'ext/' + h.replace('/','_')
    f = f"top/top_{h.replace('/','_')}.npy"
    if os.path.exists(f):
        a = np.load(f); inv = mids[chunk_of(i)]
        for mid in np.unique(a[:,0]).astype(int):
            acc[inv[mid]]['top'].append(a[a[:,0]==mid][:,1:])
    x = np.loadtxt(d+'/brti1.csv', delimiter=',', ndmin=2)
    if x.size: b1.append(x)
    x = np.loadtxt(d+'/brti5.csv', delimiter=',', ndmin=2)
    if x.size: b5.append(x)
    for name, ncol in (('trade',5),('tick',7)):
        rows = collections.defaultdict(list)
        for ln in open(f"{d}/{name}.csv"):
            t, r = ln.split(',',1)
            if t in keep: rows[t].append(r)
        for t, rs in rows.items():
            acc[t][name].append(np.loadtxt(rs, delimiter=',', ndmin=2))
b1 = np.concatenate(b1); b1 = b1[np.argsort(b1[:,0], kind='stable')]; _, u = np.unique(b1[:,0], return_index=True); b1 = b1[u]
b5 = np.concatenate(b5); b5 = b5[np.argsort(b5[:,2], kind='stable')]
np.save('brti1.npy', b1); np.save('brti5.npy', b5)
meta = {}
for t in keep:
    a = acc.get(t, {})
    arr = {k: (np.concatenate(a[k]) if a.get(k) else np.zeros((0,n))) for k,n in (('top',6),('trade',5),('tick',7))}
    np.savez(f'mk/{t}.npz', **arr)
    meta[t] = {k: mk[t][k] for k in ('open','close','K','result','A') if k in mk[t]}
    meta[t].update(ntop=len(arr['top']), ntrade=len(arr['trade']), ntick=len(arr['tick']))
json.dump(meta, open('meta_ds.json','w'))
print('markets', len(meta), 'brti1', len(b1), 'brti5', len(b5))
for k in ('ntop','ntrade','ntick'):
    v = sorted(m[k] for m in meta.values()); print(k, 'median', v[len(v)//2], 'min', v[0], 'max', v[-1])
