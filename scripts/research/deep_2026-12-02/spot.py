import json, glob, subprocess, sys, datetime
root = sys.argv[1]
with open('spot.csv','w') as w:
    for f in sorted(glob.glob(root + '/2026-*/*/coinbase_ticker__*.zst')):
        p = subprocess.Popen(['zstd','-dc',f], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        for ln in p.stdout:
            try:
                r = json.loads(ln); m = json.loads(r['raw'])
                t = int(datetime.datetime.fromisoformat(m['time'].replace('Z','+00:00')).timestamp()*1000)
                w.write(f"{t},{m['price']},{m['best_bid']},{m['best_ask']},{r['recv_wall_ns']//1000000}\n")
            except Exception: pass
        p.wait()
