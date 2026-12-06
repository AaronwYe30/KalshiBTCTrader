# Edge search on the full KXBTC15M history — plan fixed before any result was computed

Written 2026-12-04 08:40 ET, before running anything below. Owner's request: "dig deeper and find an edge".
Exploratory; Holdout E (January 2027) is never read (code refuses closes from 2027-01-01).

## Data
Every KXBTC15M window from the launch (first close 2025-12-10) to 2026-12-03: Kalshi YES bid/ask at each whole
minute m = 1..14 after the open (minute m = 15 - m minutes left), from 1-minute candles (to 2026-11-28) and our
recordings (Nov 29 -> Dec 3); BTC (BRTI) at 1 Hz from CF history. Built by `rerun_all.py` (DUMP=1).

## Split (fixed now)
- **Discovery:** closes 2025-12-10 -> 2026-05-31 UTC. Patterns are searched for here only.
- **Confirmation:** closes 2026-06-01 -> 2026-12-03 UTC. Checked once, only for variants that pass discovery.

## Bet mechanics (all variants)
Buy at the ask (YES ask, or NO ask = 1 - YES bid), spread <= 5c, 10-lot taker fee, hold to settlement, at most one
bet per window per variant (first qualifying minute). Every price is also charged **+0.3c** (archive gap and
latency, from candle_check) for the pass/fail decisions. SE clustered by day (sandwich).

## Families (58 variants)
1. **Favourite surface (42):** the side priced in band B at exactly minute m. B in {0.90-0.94, 0.94-0.97,
   0.97-0.999}, m = 1..14. (Includes the D-041 rule, m = 5, all bands together, which is not one of these 42.)
2. **Kalshi overreaction (6):** at minute m = 2..13, mid change since minute m-1 of at least D (10c, 20c, 30c);
   *fade* = buy the side that just got cheaper, *follow* = buy the side that just got dearer.
3. **Kalshi moved, BTC did not (4):** as 2 with D in {10c, 20c}, and BTC's move over the same minute smaller than
   0.5 x its 15-minute volatility x sqrt(60 s); fade / follow.
4. **Favourites by time (6):** the side priced 0.90-0.999 at minute 5 (10 min left) by ET block 0-6, 6-12, 12-18,
   18-24, and weekend vs weekday (Sat/Sun ET).

## Bars (fixed now)
- **Selected in discovery:** n >= 150, P&L after fee and +0.3c > 0, t >= 2.58. (58 variants: about 0.3 expected to
  pass by chance.)
- **Confirmed:** P&L after fee and +0.3c > 0 and t >= 2.0 on the confirmation months.
- A confirmed variant is still only a candidate: it would need a pre-registered one-time test on new data
  (January 2027 via Kalshi's archive after 2027-02-01) before any money. Nothing else is added after seeing results;
  any extra look is labelled as such and counted.
