# Deep analysis of the recorded KXBTC15M data — looking for any edge

**Run:** 2026-12-02 (owner request: "do a deep analysis on the data and find any potential edge").
**Data:** research data only. Holdout P (Nov 1–28) stays locked; nothing from January (Holdout E) exists yet.
**Status:** exploratory. Nothing here is pre-registered. About 126 tests were run; at the 99% level, about 1.3 of them would look significant by luck alone.
**Scripts:** `scripts/research/deep_2026-12-02/` (see its README). **Raw outputs:** `docs/research/deep_2026-12-02/*.txt`.

---

## Summary in plain language

**No usable edge was found in the 15-minute Bitcoin market.** The data shows why, and the reasons are structural rather than bad luck:

1. **Kalshi's prices move before our data arrives.** When Bitcoin jumps, Kalshi's price has already finished moving 0.1–0.3 s *before* the BTC index update reaches us. It has also done most of its move (84%) by the time a Coinbase price change reaches us. Any strategy that reacts to price news is always late from a home computer.
2. **Prices are accurate.** Our model never beat Kalshi's own price at any time before close. Favourites, long shots and "nearly certain" contracts were all priced about right.
3. **Market makers as a group earn nothing.** Over 1.3 billion contracts, the traders who post buy and sell orders broke even (−0.06¢ per contract). The traders who buy at the current price lost about the fee (−0.73¢). The money goes to Kalshi's fees, not to anyone with an edge.
4. **Order-flow signals are far too small.** Recent buying pressure and the size of the waiting orders predict price moves of under 0.1¢. A trade costs about 2.25¢.

---

## 1. Data used

| Item | Amount |
|---|---|
| Recordings | 2026-11-29 04:39 UTC → 2026-12-02 03:00 UTC (71 closed hours; research period E) |
| Settled markets with full book + BTC index | 281 (2 more were in the hour still being written, so excluded) |
| Order book | rebuilt from 213M updates; matches Kalshi's own ticker at the same timestamp 99.78% of the time |
| Trades | 15.8 million trades, 1.33 billion contracts |
| BTC index (BRTI) | 252,791 one-second values and 1.26M five-times-a-second values |
| Coinbase BTC-USD | 780k ticker messages (Dec 1 13:17 UTC onward, 14.5 h, 54 markets) |
| Settlement check | Recomputed outcome matches Kalshi's in 281/281 (one value off by 1¢ from float rounding in this quick script; the outcome still matched) |
| Historical (research P) | 3,696 markets (Sep 23 – Oct 31), last trade at 600/300/120/60/30 s before close |
| Our measured delays | book updates arrive ~3 ms (median) after Kalshi's timestamp, p99 85 ms; BRTI 5 Hz values arrive ~31 ms after the index timestamp |

---

## 2. Results

### A. Who makes money on the trades? (`a_maker.txt`)
Every recorded trade is held to settlement; the price is the one the taker paid. Confidence intervals are 99% market-cluster bootstrap.

| Slice | Taker gross | Fee | Taker net | Maker (no fee) |
|---|---|---|---|---|
| All trades | +0.06¢ [−0.39, +0.52] | 0.79¢ | −0.73¢ | −0.06¢ |
| 600–900 s before close | +0.62¢ | 1.50¢ | −0.89¢ | −0.62¢ |
| 60–120 s | −0.11¢ | 0.28¢ | −0.39¢ | +0.11¢ |
| 0–10 s | −0.11¢ [−0.15, −0.07] | 0.02¢ | −0.13¢ | **+0.11¢** (only significant cell) |
| By price paid (7 buckets) | all CIs include 0 | | | |

**Reading:** the quoted spread only just pays for adverse selection. Makers as a group earn about zero, and that is *before* queue position: a new order joins behind thousands of contracts. The one positive cell (makers in the last 10 s, +0.11¢) is tiny and sits behind queues of hundreds of thousands of contracts at 0.1¢ ticks. **D-037 (market making): no visible edge.**

### B. Model 0 vs the Kalshi mid, every received BTC index tick (`c1_calib.txt`)
Difference = market log loss − model log loss (positive = model better), 99% CI.

| Time to close | Decisions | Difference |
|---|---|---|
| 600–900 s | 418,282 | −0.0045 [−0.0172, +0.0069] |
| 300–600 s | 419,857 | −0.0002 [−0.0097, +0.0085] |
| 120–300 s | 248,646 | −0.0049 [−0.0184, +0.0068] |
| 60–120 s | 64,156 | −0.0147 [−0.0534, +0.0055] |
| 30–60 s | 14,100 | −0.0210 [−0.0535, +0.0016] |
| 10–30 s | 2,865 | **−0.0220 [−0.0398, −0.0005]** (market better) |
| 0–10 s | 311 | +0.0050 [+0.0005, +0.0104] (tiny sample; most books are one-sided by then) |

In the final minute the market is *more* confident than Model 0, and it is right (e.g. 30–60 s: model 0.71, market 0.75, outcome 0.93). BTC index changes have mild momentum: the variance ratio is 1.32 at 30 s and 1.41 at 2 min, with lag-1 autocorrelation of 1-s changes of 0.08. The market appears to know where the index is going before the index prints (section C).

### C. Who moves first? (`d_leadlag.txt`, `d2_cb_kalshi.txt`, `h_event.txt`, `h2_event_cb.txt`)
Measured with two independent methods, cross-correlation and event study, using our own receive clock.

- **Kalshi vs our BTC index feed:** a Kalshi mid change predicts the Model 0 fair-value change 0.1–0.3 s *later* (peak correlation 0.35 at +0.2 s). The reverse direction is ~0.
- **Event study, 8,519 index ticks that moved fair value by ≥ 3¢ (median 3.8¢):** when we received the tick, the Kalshi mid had already made **104%** of its eventual 5-second move. 72% of it had happened 0.2 s earlier.
- **Kalshi vs our Coinbase feed:** Kalshi moves in the same 100 ms step or earlier (sum of correlations: Kalshi-first 0.67, Coinbase-first 0.09).
- **Event study, 499 Coinbase jumps of ≥ $15 in 200 ms:** when we received the jump, Kalshi had already made **84%** of its move. The remaining ~0.6¢ happens within 0.3 s, well below the ~2.25¢ cost of a trade.

**Reading:** Kalshi's market makers see the exchanges that make up the BTC index (and probably faster venues) before both feeds reach us. **D-032 (speed gap): answered, no window for us.** Recording more exchanges at home would not fix this, because Kalshi is already ahead of Coinbase as we receive it.

### D. Taker strategies with real prices and latency (`c2_taker.txt`)
Rules: first signal per market; an IOC order at the decision price; filled at the book seen L ms later only if not worse; held to settlement; taker fee deducted.

- **Speed gap with Model 0** (5 time windows × 3 thresholds × 3 latencies = 45 variants): none significant. Means range from −7.6¢ to +14.9¢ with wide CIs. Fill rates fall as latency grows, a sign that the good prices disappear first.
- **Favourites by price band** (12 variants): the only "significant" cells are in the last 30 s with 10, 12 and 21 trades that all won. Those intervals are degenerate. At the prices paid, zero losses in those runs had a 14%, 55% and 73% chance respectively.
- **Favourites the model also backs** (3 variants): nothing.
- **Total:** 59 variants; 3 "above 0" (all the degenerate all-win cells); about 0.3 expected by chance.

### E. Late favourites, pooled properly (`e_fav.txt`, `e_fav_researchP.txt`)
This is the idea with the best outside evidence. The test compares observed wins with the sum of prices paid.

| Source | Window | Price band | n | Gross | Net | z |
|---|---|---|---|---|---|---|
| Recordings (ask, +50 ms) | 30–60 s | 0.80–0.95 | 35 | +6.5¢ | +5.6¢ | +1.09 |
| Recordings | 60–90 s | 0.80–0.95 | 70 | +1.6¢ | +0.7¢ | +0.38 |
| Recordings | 90–150 s | 0.80–0.95 | 114 | −6.0¢ | −6.8¢ | −1.91 |
| Research P (last trade) | 60 s | 0.80–0.95 | 409 | +1.5¢ | +0.8¢ | +0.94 |
| Research P | 30 s | 0.80–0.95 | 136 | −1.2¢ | −1.8¢ | −0.45 |
| Research P | 120 s | 0.80–0.95 | 775 | −1.6¢ | −2.2¢ | −1.39 |

The sign flips between neighbouring windows and no |z| exceeds 2.1. **The final-minute favourite idea is not supported by our data.** The outside study's +2.67¢ came from an unpublished selection rule; simple price bands do not reproduce it.

### F. Order flow and book imbalance (`f_flow.txt`)
Over 666,100 grid points (every 250 ms, 120–900 s before close), signed taker flow over the last second and top-of-book size imbalance both have correlation ≤ 0.02 with the next 1–5 s mid change. The extreme deciles predict at most ±0.06¢. **Dead as a taker signal** (cost ≈ 2.25¢).

### G. Two last checks (`g_extra.txt`)
- **"Locked" outcomes** (the model says ≥ 99.9% but the price is ≤ 99¢, final minute): only 10 markets in 281, and 1 of them lost. When the market disagrees that strongly, it usually has a reason.
- **First 30 s after open:** Model 0 EV > 2¢ gave −4.5¢ (SE 4.4) at 50 ms and +0.8¢ (SE 4.9) at 250 ms. Nothing.

---

## 3. What this means for the project

- **Strategy family 1** (model vs taker prices): ruled out on Holdout P (H-001/H-002) and again here on sub-second data.
- **Family 2** (model + exchange spot lead): ruled out. Kalshi moves before our BRTI and Coinbase feeds (section C).
- **Family 3** (passive quoting, D-037): makers as a group earn ~0 before queue disadvantage. A queue-aware simulation could only make this worse. One sliver: makers in the last 10 s earned +0.11¢, behind very deep queues.
- **Family 4** (regime filters): no base edge to filter.
- **Late favourites:** not supported (section E).

Against the §7.5 go/no-go gate, nothing on KXBTC15M qualifies to pre-register for Holdout E. **This is the owner's go/no-go decision (Stage 3).** The options are:
1. **No-go on KXBTC15M** and stop. The project has done its job cheaply.
2. **Pivot the tooling to a less competitive market.** The recorder, book rebuild, settlement checker and holdout rules all carry over. Candidates need their own settlement work and a few weeks of recording before any test.
3. **Keep recording to Feb 1 anyway** (cheap) and re-run these scripts on the full December set. This gives about 10× the markets. It is unlikely to overturn section C, which is mechanical, but it would tighten sections A, D and E.

## 4. Caveats
- 281 markets over ~3 days is a small sample for strategy P&L (sections D and E). The lead–lag result (C) rests on 8,519 + 499 events and is not sample-limited.
- Times are our Mac's receive times. They are the right clock for "can we act in time", but they include our network delay; a faster setup would see the feeds earlier.
- The fee uses the exact formula without per-order rounding (rounding only makes takers worse).
- Book rebuild skips sequence-gap checks (the recorder logged 0 gaps); 99.78% top-of-book agreement with Kalshi's ticker.
- Exploratory: ~126 tests. None of this is a result that may be traded on; any idea would still need pre-registration and Holdout E.
