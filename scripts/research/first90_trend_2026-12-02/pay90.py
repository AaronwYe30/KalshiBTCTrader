import json, math
mk = json.load(open('markets.json'))
px = {}
for ln in open('rec_brti1.csv'):
    t, v = ln.split(','); t = int(t)
    if t % 1000 == 0: px[t] = float(v)
q = {}
for ln in open('tick90_parts.txt'):
    a = ln.split()
    if len(a) != 4: continue
    t, ts, b, k = a[0], int(a[1]), float(a[2]), float(a[3])
    if t not in q or ts > q[t][0]: q[t] = (ts, b, k)
R = []
for t, m in mk.items():
    if m.get('result') not in ('yes','no') or t not in q: continue
    o = m['open']; p0, p90 = px.get(o), px.get(o+90000)
    ts, bid, ask = q[t]
    if p0 is None or p90 is None or p90 == p0 or ts < o + 60000: continue
    up = p90 > p0; yes = m['result'] == 'yes'
    price = ask if up else 1 - bid          # taker buys YES at ask, or NO at 1 - yes_bid
    if not (0 < price < 1): continue
    win = yes if up else not yes
    fee = 0.07 * price * (1 - price)
    R.append((up, win, price, (1 if win else 0) - price - fee, abs(p90-p0)))
def summ(S, name):
    n = len(S); w = sum(s[1] for s in S); pr = sum(s[2] for s in S)/n; pl = [s[3] for s in S]
    mu = sum(pl)/n; se = math.sqrt(sum((x-mu)**2 for x in pl)/(n-1)/n)
    print(f'{name:28s} n={n:3d}  right {100*w/n:5.1f}%  avg price paid {100*pr:5.1f}c  P&L/contract after fee {100*mu:+5.1f}c (SE {100*se:.1f})')
print('Follow the first-90 s trend at 90 s, taker at the quoted price, held to settlement (recorded Nov 29 - Dec 2):')
summ(R, 'all windows')
summ([r for r in R if r[0]], 'trend up -> buy YES')
summ([r for r in R if not r[0]], 'trend down -> buy NO')
summ([r for r in R if r[4] >= 50], 'move >= $50 only')
summ([r for r in R if r[4] >= 100], 'move >= $100 only')
