"""KalshiBot's settled live bets (session 2026-12-02 00:18 ET) re-priced at the real Kalshi quote at the same second."""
import csv, os, datetime, numpy as np
UTC = datetime.timezone.utc
QZ = np.load('quotes.npz'); Q = {t: QZ[t] for t in QZ.files}
rows = list(csv.DictReader(open(os.path.expanduser('~/mnt/KalshiBot/btc15_predictions.csv'))))
fee = lambda q: 0.07 * q * (1 - q)
tms = lambda s: int((datetime.datetime.strptime(s, '%Y-%m-%d %H:%M:%S') + datetime.timedelta(hours=5)).replace(tzinfo=UTC).timestamp() * 1000)
P = R = 0; still = n = wins = 0; Sp = Sv = Sp0 = Sv0 = 0
for r in rows:
    if not r['bet_side'] or not r['bet_pnl'] or r['ticker'] not in Q or r['session_id'] != '2026-12-02 00:18:37': continue
    q = Q[r['ticker']]; k = np.searchsorted(q[:, 0], tms(r['predicted_at_et']), side='right') - 1
    yb, ya = q[k, 2], q[k, 3]; side = r['bet_side']; c = int(r['bet_contracts'])
    ask = ya if side == 'YES' else 1 - yb; won = (r['result'] == 'OVER') == (side == 'YES')
    real = c * won - c * ask - np.ceil(round(0.07 * c * ask * (1 - ask) * 100, 6)) / 100
    pf = 0.5 * (yb + ya) / 2 + 0.5 * float(r['model_p_up']); p = pf if side == 'YES' else 1 - pf
    ok = p - ask - fee(ask) >= 0.02; px0 = float(r['bet_price'])
    print(f"{r['predicted_at_et'][11:16]} {side:<3} {c:>3} | paper {px0:.2f} {float(r['bet_pnl']):+6.2f} | real ask {ask:.2f} {real:+6.2f} | still a bet: {'yes' if ok else 'no'}")
    n += 1; still += ok; P += float(r['bet_pnl']); R += real; wins += won; Sp += ask; Sv += ask * (1 - ask); Sp0 += px0; Sv0 += px0 * (1 - px0)
print(f'settled bets {n}: paper P&L {P:+.2f}; same bets at the real ask {R:+.2f}; still qualify at real prices {still}')
print(f'wins {wins}: expected {Sp0:.1f} at the paper prices (z {(wins-Sp0)/np.sqrt(Sv0):+.2f}); expected {Sp:.1f} at the real prices (z {(wins-Sp)/np.sqrt(Sv):+.2f})')
