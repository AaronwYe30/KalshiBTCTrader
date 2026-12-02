exec(open('kb_replay.py').read())
import csv
isOver = isE & (cl > CUT); isRec = isE & (cl <= CUT)
d0 = lambda s: datetime.datetime.fromtimestamp(s/1000, UTC).strftime('%m-%d %H:%M')
print('recorded windows before deployed cutoff', int(isRec.sum()), d0(cl[isRec][0]), '->', d0(cl[isRec][-1]),
      '| after cutoff (overnight live run period)', int(isOver.sum()), d0(cl[isOver][0]), '->', d0(cl[isOver][-1]), 'UTC')
print('\n=== A. Sep 23-Oct 31 (3,696 windows; only 5:00 and 10:00 have a Kalshi price: last trade) ===')
for pm, pl in ((0, 'ask = last trade (optimistic)'), (0.005, 'ask = last trade + 0.5c')):
    for slip, near in ((0, 0), (0.01, 12)):
        summ(f'{pl}, slip {int(slip*100)}c, near-line {near}', run(isP, 'P', slip, near, pm, cps=(2, 3)))
print('\n=== B. Recorded Nov 29 - Dec 2 04:30 UTC, model fit on Sep-Oct only, real Kalshi quotes ===')
for slip, near in ((0, 0), (0.01, 12)):
    summ(f'all 4 checkpoints, slip {int(slip*100)}c, near-line {near}', run(isRec, 'P', slip, near, 0))
summ('5:00/10:00 only, slip 0, near-line 0', run(isRec, 'P', 0, 0, 0, cps=(2, 3)))
print('\n=== C. Overnight Dec 2 04:30-13:45 UTC (same period as the live run) ===')
for which in ('deployed', 'P'):
    for slip, near in ((0, 0), (0.01, 12)):
        rC = summ(f'{which} model, slip {int(slip*100)}c, near-line {near}', run(isOver, which, slip, near, 0))
print('\n=== D. All recorded windows (B+C), model fit on Sep-Oct only ===')
for slip, near in ((0, 0), (0.01, 12)):
    summ(f'slip {int(slip*100)}c, near-line {near}', run(isE, 'P', slip, near, 0))
# --- compare with the live bets
print('\n=== Live bets vs replay (deployed model, slip 0, no near-line) and recorded quotes ===')
rep = {tick[r['i']]: r for r in run(isOver | isRec, 'deployed', 0, 0, 0)}
rows = list(csv.DictReader(open(os.path.expanduser('~/mnt/KalshiBot/btc15_predictions.csv'))))
ti = {t: i for i, t in enumerate(tick)}
print('time(ET) cp     | bot: side px  CBgap  | rec quote ask(at t, t+1s) BRTIgap | replay: cp side px | result')
for r in rows:
    if not r['bet_side']: continue
    et = datetime.datetime.strptime(r['predicted_at_et'], '%Y-%m-%d %H:%M:%S'); t = int((et + datetime.timedelta(hours=5)).replace(tzinfo=UTC).timestamp() * 1000)
    i = ti.get(r['ticker']); side = r['bet_side']
    qa = qb = None; bg = None
    if i is not None:
        q = Q.get(r['ticker'])
        if q is not None:
            def at(tt):
                k = np.searchsorted(q[:, 0], tt, side='right') - 1
                return None if k < 0 else (q[k, 3] if side == 'YES' else 1 - q[k, 2])
            qa, qb = at(t), at(t + 1000)
        S, _ = val(np.array([t])); bg = float(S[0] - K[i])
    rp = rep.get(r['ticker'])
    print(f"{r['predicted_at_et'][11:]} {r['checkpoint']:>5} | {side:<3} {float(r['bet_price']):.2f} {float(r['spot'])-float(r['target_price']):+7.1f} | "
          f"{'-' if qa is None else round(qa,3)} {'-' if qb is None else round(qb,3)} {'-' if bg is None else round(bg,1):>7} | "
          f"{('%s %s %.2f' % (['0:05','1:00','5:00','10:00'][rp['cp']], 'YES' if rp['side']=='Y' else 'NO', rp['px'])) if rp else 'no bet':<15} | {r['result']}"
          + (f" (rec {'OVER' if Y[i] else 'UNDER'})" if i is not None else ''))
