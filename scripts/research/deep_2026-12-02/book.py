"""Rebuild top of book for KXBTC15M from orderbook_delta files, hour by hour, resumable.
usage: book.py <raw_root> <hours_file> <start_idx> <end_idx> <outdir> <deadline_epoch>
Processes hours[start..end) sequentially; hours[start] is warm-up (no output) unless start==0.
State is pickled after each hour so the next call resumes."""
import sys, os, re, json, glob, subprocess, pickle, time
import numpy as np
root, hf, s, e, out, deadline = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], float(sys.argv[6])
hours = [l.strip() for l in open(hf) if l.strip()[:10] < '2027-01-01']   # never Holdout E (D-038)
st_path = f"{out}/state_{s}_{e}.pkl"
if os.path.exists(st_path):
    st = pickle.load(open(st_path, 'rb'))
else:
    st = {'next': s, 'books': {}, 'session': None, 'mids': {}}
RD = re.compile(r'^\{"recv_wall_ns": (\d+).*?"session_id": "([^"]+)".*?market_ticker\\":\\"(KXBTC15M-[^\\]+)\\".*?price_dollars\\":\\"([0-9.]+)\\",\\"delta_fp\\":\\"(-?[0-9.]+)\\",\\"side\\":\\"(yes|no)\\".*?ts_ms\\":(\d+)')
while st['next'] < e and time.time() < deadline:
    i = st['next']; h = hours[i]; emit = (i > s) or s == 0
    books = st['books']
    ev = []  # (mid_id, ts, recv, bid, bsz, ask, asz)
    mids = st['mids']
    for f in sorted(glob.glob(f"{root}/{h}/orderbook_delta__*.zst")):
        p = subprocess.Popen(['zstd', '-dc', f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for ln in p.stdout:
            m = RD.match(ln)
            if m is None:
                if 'orderbook_snapshot' in ln:
                    r = json.loads(ln); sess = r['session_id']
                    if sess != st['session']:
                        st['session'] = sess; books.clear()
                    msg = json.loads(r['raw'])['msg']; t = msg.get('market_ticker')
                    if t and t.startswith('KXBTC15M'):
                        yb = {int(round(float(px)*1000)): float(sz) for px, sz in msg.get('yes_dollars_fp') or [] if float(sz) > 0}
                        nb = {int(round(float(px)*1000)): float(sz) for px, sz in msg.get('no_dollars_fp') or [] if float(sz) > 0}
                        books[t] = [yb, nb, max(yb) if yb else -1, max(nb) if nb else -1, None]
                continue
            recv, sess, t, px, d, side, ts = m.groups()
            if sess != st['session']:
                st['session'] = sess; books.clear(); continue
            b = books.get(t)
            if b is None: continue
            k = 0 if side == 'yes' else 1
            lv = b[k]; pr = int(round(float(px)*1000)); nv = lv.get(pr, 0.0) + float(d)
            if nv > 1e-9: lv[pr] = nv
            else: lv.pop(pr, None)
            best = b[2+k]
            if pr > best and nv > 1e-9: b[2+k] = pr
            elif pr == best and nv <= 1e-9: b[2+k] = max(lv) if lv else -1
            yb, nbp = b[2], b[3]
            q = (yb, lv.get(yb) if k == 0 else b[0].get(yb), nbp, b[1].get(nbp))
            q = (yb, b[0].get(yb, 0.0), nbp, b[1].get(nbp, 0.0))
            if b[4] is None or q[0] != b[4][0] or q[2] != b[4][2]:
                b[4] = q
                if emit:
                    mid = mids.setdefault(t, len(mids))
                    ev.append((mid, int(ts), int(recv)//1000000, yb, q[1], 1000 - nbp if nbp >= 0 else -1, q[3]))
        p.wait()
    if emit and ev:
        a = np.array(ev, dtype=np.float64)
        np.save(f"{out}/top_{h.replace('/','_')}.npy", a)
    st['next'] = i + 1
    pickle.dump(st, open(st_path, 'wb'))
    print(h, len(ev), flush=True)
json.dump(st['mids'], open(f"{out}/mids_{s}_{e}.json", 'w'))
