#!/usr/bin/env python3
"""Turn sim_all.json into the two files the results page reads: rules.json (one row per rule) and monthly.json
(one row per rule and month). Each is {rows, meta}; meta carries this script and sim_all.py so the numbers can be
checked and rerun. Verdict words are set here, from the rule's own numbers, by the thresholds below."""
import json, os
D = os.path.expanduser('~/mnt/KalshiBTCTrader/docs/research/dig_2026-12-04'); HERE = os.path.dirname(os.path.abspath(__file__))
sim = json.load(open(f'{D}/sim_all.json'))
GROUP = {'FAV': 'Favourites', 'LONG': 'Long shots', 'Alwa': 'Every window', 'Satu': 'Day of week', 'Frid': 'Day of week', '4-8p': 'Time of day',
         'Mode': 'Models', 'H-00': 'Models', 'Kals': 'KalshiBot', 'Firs': 'BTC moves', '5-mi': 'BTC moves', 'Repe': 'Last window',
         'Reve': 'Last window', 'Boun': 'Last window', 'Targ': 'Month low', 'Over': 'Favourites'}
WHAT = {
 'Overnight favourite (candidate)': 'Buy the side priced 90-99.9c with exactly 10 min left, only between midnight and 6 am Eastern',
 'FAV90 at 10 min left': 'Buy the side priced 90-99.9c with exactly 10 min left, any hour',
 'FAV90 first 5-10 min left': 'Buy the 90c+ side the first time it appears with 10 to 5 min left',
 'FAV90 at 5 min left': 'Buy the 90c+ side with 5 min left', 'FAV90 at 2 min left': 'Buy the 90c+ side with 2 min left',
 'FAV90 at 1 min left': 'Buy the 90c+ side with 1 min left', 'FAV80-95 at 2 min left': 'Buy the side priced 80-95c with 2 min left',
 'FAV80-95 at 1 min left': 'Buy the side priced 80-95c with 1 min left',
 'LONGSHOT 2-10c at 10 min left': 'Buy the side priced 2-10c with 10 min left', 'LONGSHOT 2-10c at 5 min left': 'Buy the side priced 2-10c with 5 min left',
 'Always YES at 1:00': 'Buy YES 1 minute into every window', 'Always NO at 1:00': 'Buy NO 1 minute into every window',
 'Saturday YES at 1:00': 'Buy YES 1 minute in, Saturdays only', 'Friday NO at 1:00': 'Buy NO 1 minute in, Fridays only',
 '4-8pm ET underdog at 5 min left': 'Buy the side under 50c with 5 min left, 4-8 pm Eastern only',
 'Model 0 edge >=3c (H-001 as a bet)': 'Bet when our basic price model says a side is 3c+ too cheap after fees (H-001)',
 'Model 0 edge >=5c': 'Same model, only when it says 5c+ too cheap',
 'H-005 direction model >=5c': 'Bet when the trained direction model says a side is 5c+ too cheap (H-005)',
 'H-005 direction model >=10c': 'Same model, only when it says 10c+ too cheap',
 'KalshiBot H-MAIN (main bot rule)': "KalshiBot's main rule: its model blended 50/50 with Kalshi's price, 2c+ edge, BTC $12+ from the target",
 'KalshiBot H-NL1 (near the line)': "KalshiBot's rule when BTC is within $12 of the target",
 'KalshiBot H-CS1 (confident strike)': "KalshiBot's confident-strike rule: wait for its model to be 70%+ sure, then buy at a 2c edge",
 'First 2 min move >=$50: follow': 'BTC moved $50+ in the first 2 minutes: bet it keeps going',
 'First 2 min move >=$50: fade': 'BTC moved $50+ in the first 2 minutes: bet it comes back',
 'Repeat last window': 'Bet the side that won the previous window', 'Reverse last window': 'Bet the side that lost the previous window',
 'Bounce after a big move (|z|>=3)': 'After a window that ended far from its target, bet the opposite way next window',
 'Target within $100 of the month low: YES': "Bet UP when the target is within $100 of the month's lowest price so far",
 '5-min move > 2 SD: follow': 'BTC made an unusually big 5-minute move: bet it keeps going',
 '5-min move > 2 SD: fade': 'BTC made an unusually big 5-minute move: bet it comes back'}
def verdict(r):
    rc = r['recent_cents']
    if r['cents'] <= 0: return 'Loses money'
    if rc is None or rc <= 0.3: return 'Worked early, stopped'
    if r['t'] >= 3: return 'Best candidate, unproven'
    if r['t'] >= 2: return 'Small edge, unproven'
    return 'Could be luck'
LAB = {'2025-12': "Dec '25", '2026-12': "Dec '26"}
rows, mrows = [], []
for r in sim['rules']:
    rows.append(dict(rule=r['name'], group=GROUP.get(r['name'][:4], 'Other'), what=WHAT.get(r['name'], ''), verdict=verdict(r), bets=r['bets'],
                     won_pct=round(100 * r['won'], 1), price_c=round(100 * r['price'], 1), cents=r['cents'], t=r['t'], recent_cents=r['recent_cents'],
                     lose_year_pct=r['lose_year_pct'], lose_year_recent_pct=r['lose_year_recent_pct'],
                     flat_total=round(r['flat']['total']), flat_worst=round(r['flat']['worst_drop_usd']),
                     live_total=round(r['qk_live']['total']), live_worst_pct=r['qk_live']['worst_drop_pct'],
                     hind_total=round(r['qk_hindsight']['total']), hind_worst_pct=r['qk_hindsight']['worst_drop_pct'],
                     months_up=r['months_positive'], months_traded=r['months_traded']))
    for m, f, l, h in zip(sim['months'], r['flat']['monthly'], r['qk_live']['monthly'], r['qk_hindsight']['monthly']):
        mrows.append(dict(rule=r['name'], month=m, label=LAB.get(m, __import__('datetime').date(int(m[:4]), int(m[5:]), 1).strftime('%b')),
                          flat=round(f), qk_live=round(l), qk_hind=round(h)))
meta = [dict(label='sim_all.py', value=open(f'{HERE}/sim_all.py').read(), type='code', lang='python'),
        dict(label='build_page_data.py', value=open(__file__).read(), type='code', lang='python'),
        dict(label='Input', value='~/work/bets_all.json from scripts/research/rerun_2026-12-03/rerun_all.py with DUMP=1: every bet of every rule, KXBTC15M closes 2025-12-10 -> 2026-12-03, Kalshi 1-minute bid/ask (recordings Nov 29 -> Dec 3), BTC from CF BRTI'),
        dict(label='Made', value=sim['generated'])]
json.dump(dict(rows=rows, meta=meta), open(f'{D}/page_rules.json', 'w'))
json.dump(dict(rows=mrows, meta=meta), open(f'{D}/page_monthly.json', 'w'))
print(len(rows), 'rules,', len(mrows), 'monthly rows'); print(json.dumps(rows[5])); print(json.dumps(mrows[0]))
