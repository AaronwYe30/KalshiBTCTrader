"""O6. How unusual were the recorded days for the first-90-second trend? Research P (Sep 23-Oct 31): share of windows
where a >= $50 move in the first 90 s held to settlement, overall and in consecutive 3-day blocks; vs the recordings."""
import numpy as np
exec(open('m_train.py').read().split("out = {")[0])
A = np.load('brti_1hz_all.npy'); m = dict(zip(A[:,0].astype(np.int64).tolist(), A[:,1].tolist()))
def held(idx):
    out = []
    for i in idx:
        o = cl[i] - 900000; p0, p90 = m.get(o), m.get(o + 90000)
        if p0 is None or p90 is None or abs(p90 - p0) < 50: continue
        out.append((cl[i], (p90 > p0) == (Y[i] == 1)))
    return out
P = held(np.flatnonzero(allP)); E = held(np.flatnonzero(te))
print(f'research P: {len(P)} windows with a >= $50 first-90 s move, held {np.mean([h for _, h in P]):.3f}')
print(f'recordings: {len(E)} windows, held {np.mean([h for _, h in E]):.3f}')
days = np.array([c // 86400000 for c, _ in P]); hv = np.array([h for _, h in P]); d0 = days.min()
blocks = [hv[(days >= d) & (days < d + 3)].mean() for d in range(d0, days.max() - 1, 3) if ((days >= d) & (days < d + 3)).sum() >= 40]
blocks = np.array(blocks)
print(f'3-day blocks in research P: {len(blocks)}; hold rate min {blocks.min():.3f} median {np.median(blocks):.3f} max {blocks.max():.3f}; '
      f'blocks at or below the recorded rate: {(blocks <= np.mean([h for _, h in E]) + 1e-9).sum()}')
