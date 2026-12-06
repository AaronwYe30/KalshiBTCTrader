# Overnight review — 2026-12-02 (temporary, delete after reading)

**Scope:** search for any edge using the data on your Mac, plus scripts for the new market scans.
**Data:** recordings Nov 29 04:39 → Dec 2 05:00 UTC (289 windows, 73 hours) and Sep 23–Oct 31 history (3,696 windows). November and January were not touched.
**Bottom line:** still no confirmed edge. One pattern is worth watching through December, and three market scans are ready for you to run this morning.

---

## 1. The short version

| What I tested | Result | Verdict |
|---|---|---|
| **H-005 with resting orders instead of buying at the price** (no fee, no spread) | Adverse selection is strong. Orders that got filled won only 26–49% of the time, against 48–53% for all orders. Best case +8.4¢ (t 1.6) under the most optimistic fill rule; realistic fill rules give −4.5¢ to +4.7¢ | **No better than H-005.** Not worth a separate test |
| **Where H-005's bets win** (price, time, edge size, volatility, time of day, YES/NO) | Recordings: positive almost everywhere. Sep–Oct: negative almost everywhere. No slice is positive in both | **No reliable subset** |
| **Does the model know anything the price doesn't?** | At 10, 5, 2 and 1 min before close, no: the model's weight is zero once the price is included. Only at 30 s does it add a little, and that's against a stale last trade, not the live book | **No hidden information** |
| **Fade the first-90-second move** (post an order on the side the move went *against*) | All windows: +1–2¢ (t < 0.7). After moves ≥ $50: **+6 to +9¢ (t 1.3–1.85, 91 windows)**. Following the move loses by the same amount | **Watch through December** (details in §3) |
| **Time of day** (Sep–Oct, 48 cells) | 2 cells flagged, both the same effect: underdogs 4–8 pm ET underpriced at 5 min left (+4¢, z 2.7). About 0.5 flags expected by luck; not confirmed on the recordings (too few windows) | **Probably noise** |
| **Big trades push the price too far?** (17,642 big prints) | The price moves 0.57¢ and fair value 0.38¢, so big traders are mostly informed. The overshoot that reverts is only ~0.07¢ | **Too small** |
| **First seconds of each window** | The target is published 0.6 s after the open; trades in the first 2/5/15/60 s show no taker or maker advantage | **Nothing** |

About 160 tests were run tonight, so at the 99% level 1–2 would look significant by luck alone. None of the results stands out beyond that.

---

## 2. H-005 as resting orders (`o2_maker.txt`, M1)
Rule: when the model says a side is underpriced vs that side's **best bid** by ≥ θ, post an order at that bid. One order per window, cancelled after 60 s or at 1 minute before close. Fill rules from optimistic to pessimistic: **touch** (any trade at our price), **queue** (only after the size ahead of us has traded), **through** (only if the price trades through ours).

| θ | Cancel | Filled | Won when filled (vs all orders) | P&L per filled contract, queue rule |
|---|---|---|---|---|
| 3¢ | 60 s | 25% | 46% (53%) | +4.7¢ (t 0.8) |
| 3¢ | 1 min left | 67% | 33% (53%) | +0.6¢ (t 0.2) |
| 5¢ | 60 s | 24% | 41% (52%) | +0.8¢ (t 0.1) |
| 5¢ | 1 min left | 67% | 31% (52%) | −1.2¢ (t −0.4) |
| 8¢ | 60 s | 20% | 36% (48%) | −3.1¢ (t −0.5) |

**Why it doesn't help:** your order mostly gets filled when the price is moving *against* you (someone better informed sells into your bid). The fee you save is eaten by that. This matches the deep analysis: market makers as a whole earn about 0.

## 3. First-90-second fade (`o2_maker.txt` M2, `o6_first90_history.txt`)
At 1:30 into each window, post an order on the side *opposite* to BRTI's move over the first 90 s, joining the best bid.

| Windows | Cancel | Fill rule | P&L per contract |
|---|---|---|---|
| all 287 | 60 s | queue | +1.3¢ (t 0.4) |
| move ≥ $50 (91) | 60 s | queue | **+7.6¢ (t 1.5)** |
| move ≥ $50 (91) | to 1 min left | queue | +6.3¢ (t 1.3) |
| move ≥ $50, follow instead of fade | 60 s | queue | −12.0¢ (t −2.3) |

**The catch:** in the recorded days, big early moves held only **63.7%** of the time. In Sep–Oct they held **73.3%** (790 windows), and **none of the twelve 3-day blocks in Sep–Oct was as low as 63.7%** (range 65.1–84.7%). The market priced the trend side at about 73¢. At the Sep–Oct hold rate, the fade earns about zero.

So the profit comes from the recorded days being unusual, either luck or a real change in how BTC behaves. **Next step:** re-run on all of December as it accumulates. If it still holds over ~3 weeks (about 300 big-move windows), it could be registered as a second test for January, with a stricter pass mark because it would be a second test.

## 4. H-005 breakdown (`o1_breakdown.txt`)
- **Overall:** recordings 127 bets, +7.3¢ (SE 3.9); Sep–Oct 1,655 bets, −1.5¢ (SE 1.0).
- **No slice is positive in both datasets.** The closest:
  - "last 5 min": +1.5¢ / +0.1¢
  - "mid volatility": +8.6¢ / +0.9¢
  - "0–9 am ET": +12.5¢ / +0.0¢

  These are noise-sized.
- **Blend test** (Sep–Oct, outcome ~ price + model): the model's weight is +0.14, −0.10, −0.16, +0.01 at 10/5/2/1 min, with every 99% CI covering 0. At 30 s it is +0.47 [+0.01, +0.90], which reflects how stale the last trade is that close to the end.

## 5. Other checks
- **Time of day** (`o3_hours.txt`, `o3b_hours_rec.txt`): Sep–Oct shows 4–8 pm ET underdogs underpriced at 2–5 min left (z 2.4–2.7). On the recordings (at 10/5/2 min left): n = 31/16/3, +1.4¢ / +2.0¢ / −14.2¢. Not confirmed.
- **Big trades** (`o4_bigtrades.txt`): excess move +0.19¢ at 1 s, +0.12¢ at 60 s. Informed, not overshooting.
- **Opening seconds** (`o5_open.txt`): taker gross −1.4¢ / +0.5¢ / −0.6¢ / +0.4¢ by time bucket, all CIs wide around 0.

---

## 6. Run these this morning (window 3; recorders keep running)
All three scans are read-only public downloads (no key, no orders) and resume if interrupted. Run the quick **smoke** tests first (1–2 min each) and paste me the output:
```
cd ~/Documents/Projects/KalshiBTCTrader
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py sister --smoke
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py categories --smoke
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py weather --smoke
```
If those work, run the full scans one at a time (about 20, 40 and 10 minutes):
```
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py sister --trades
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py categories
.venv/bin/python scripts/research/overnight_2026-12-02/kalshi_scan.py weather
```
Reports are saved to `data/derived/scan/<mode>_report.txt`.

**What each one does:**
- **sister:** ETH/SOL/XRP/DOGE/HYPE/BNB 15-minute markets (October 2026, up to 1,000 sampled windows each). Spreads, whether buying at the ask pays by price level at 10/5/2/1 min left, and, with `--trades`, who earns (takers vs makers). This checks whether the less-traded siblings are less efficient than BTC.
- **categories:** every Kalshi category. Top 8 series by volume, up to 150 markets each (settled Oct 1–Nov 15), prices at 24 h / 6 h / 1 h before close. Shows where buying cheap or expensive contracts pays after fees, with the count of tests and the count expected by luck.
- **weather:** daily-high temperature markets for up to 8 cities, using day-ahead forecasts from the free Open-Meteo "previous runs" archive. It fits forecast bias and error on the first 60% of days, then on the remaining days compares model vs market accuracy and simulates buying when the model beats the ask by ≥ 5¢. It also checks its reading of the bracket rules against Kalshi's actual results.

**Built-in safeguards:** each scan uses a fixed past window and leaves later data untouched, so anything promising can be tested once on unseen data. KXBTC15M is not scanned. The default rate is gentle (`--rate 50`) so the recorder isn't affected.

## 7. Files
- Scripts: `scripts/research/overnight_2026-12-02/` (o1–o6 analyses, `kalshi_scan.py`)
- Outputs: `docs/research/overnight_2026-12-02/*.txt`
- Spec updated to v2.7.2 (§7.7); Project copies synced.
- This review file is not part of the project record. **Delete it when you're done** (`rm OVERNIGHT_REVIEW_2026-12-02.md`).
