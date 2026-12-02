# 15-minute direction model ("guess each window"): build and honest test

**Run:** 2026-12-02. **Request:** a model that guesses each 15-minute window's outcome (YES = BTC settles at or above the target) with a 75% success rate.
**Status:** exploratory, not pre-registered, not for trading. Holdout P (Nov 1–28) was never loaded: the series builder skips those days. Nothing from January exists yet.
**Scripts:** `scripts/research/direction_model_2026-12-02/`. **Outputs:** `docs/research/direction_model_2026-12-02/*.txt`. **Model file:** `data/derived/direction_model/model_20261202.json` (gitignored).

## Short answer
- **At the start of a window, nobody can guess 75%.** The model gets 54% right (out-of-sample, ~3,700 windows), and Kalshi's own opening price does about the same. Even guessing only on its 5% most confident windows, the model reaches 63%.
- **75% is reached from about 7 minutes before close** (8 minutes into the window). At that point BTC has usually moved clearly to one side of the target. On the Nov 29–Dec 2 test it was right 77% of the time at 7 minutes left, 87% at 3 minutes and 96% at 1 minute.
- **75% earlier is possible only by skipping most windows.** At 1 minute in, the most confident 10% of windows are right 76% of the time; at 2 minutes in, the top 25% are right 79%.
- **None of this makes money.** Whenever the model is right 75–90% of the time, Kalshi's price already says the same thing: the favourite costs 75–90¢. Buying the model's pick at the real price lost money or broke even at every point we tested.

## Data
- **Labels:** 3,696 settled markets from research P (closes Sep 23–Oct 31; every label reproduces Kalshi's official value exactly) and 283 recorded markets from Nov 29–Dec 2 (test).
- **Inputs:** one BTC index (BRTI) value per second, 3.62M seconds in total, from the CF Benchmarks history plus our recordings. BRTI is the index the contract settles on, so it is the right source.
- **Online data:** I tried bulk BTC history from Binance and Coinbase as extra training data. This machine's network allowlist blocks both. It would not change the result at the start of a window anyway (see "Why" below).
- **Market's guess:** research P uses the last trade at 600/300/120/60/30 s before close; the recorded markets use the order book at each moment.

## Model
- **Inputs (14):**
  - the Model 0 z-score, i.e. how far BTC is from the target relative to volatility (it uses the exact settlement average in the final minute);
  - price changes over the last 10 s, 30 s, 1 min, 5 min, 15 min and 1 h, scaled by volatility;
  - movement since the window opened, and the gap at open;
  - 15-minute volatility and its ratio to 1-hour volatility;
  - hour of day;
  - the previous window's result.
- **Method:** one logistic regression per decision time, at 17 times from 900 s to 30 s before close.
  - Fit on Sep 23–Oct 20.
  - Regularisation strength picked on Oct 21–31.
  - Refit on all of research P.
  - Tested once on Nov 29–Dec 2.
- **What it relies on:** at the open the weights are tiny (all |w| ≤ 0.06), i.e. there is almost no signal. At 5 minutes left it is driven by the z-score and the move since open, both +1.31.

## Results
**Accuracy by time before close** (`m_train.txt`). The test set has ~281 windows; at 50% accuracy the 95% margin is about ±6 points.

| Before close | Validation (Oct 21–31) | Test: model | Test: Model 0 alone | Test: Kalshi price |
|---|---|---|---|---|
| 15:00 (open) | 54.1% | 47.2% | 51.4% | 53.0% |
| 14:00 | 58.7% | 57.7% | 57.7% | 58.8% |
| 12:00 | 65.7% | 60.0% | 61.4% | 60.8% |
| 10:00 | 70.7% | 67.3% | 67.3% | 67.1% |
| 8:00 | 74.3% | 71.9% | 71.9% | 72.1% |
| **7:00** | **77.3%** | **77.2%** | 78.3% | 78.6% |
| 5:00 | 79.2% | 78.3% | 77.6% | 78.6% |
| 3:00 | 85.0% | 87.1% | 86.4% | 86.4% |
| 2:00 | 89.6% | 90.0% | 90.7% | 90.7% |
| 1:00 | 96.4% | 96.4% | 96.8% | 96.1% |
| 0:30 | 99.2% | 99.6% | 98.9% | 99.3% |

On the validation days (Oct 21–31) at the checkpoints, Kalshi's last trade was right 71.1% (10:00), 79.8% (5:00), 90.5% (2:00) and 96.2% (1:00) of the time, the same level as the model.

**Guessing only when confident** (`m_eval.txt`; out-of-sample, 5 date-blocked folds over research P plus the test, ~3,970 windows):

| Minutes into window | All windows | Top 50% | Top 25% | Top 10% | Top 5% |
|---|---|---|---|---|---|
| 0 (open) | 54.1% | 56.9% | 59.7% | 59.9% | 63.1% |
| 1 | 59.7% | 65.2% | 70.9% | **75.8%** | 79.3% |
| 2 | 63.7% | 71.1% | **78.6%** | 82.4% | 86.9% |
| 3 | 66.1% | **77.1%** | 83.4% | 90.4% | 92.4% |
| 5 | 71.1% | 81.2% | 87.9% | 95.0% | 97.5% |

**Does a correct guess pay?** (`m_eval.txt`, `m_eval2.txt`; buy the model's pick at the real ask on the recorded books, hold to settlement, taker fee paid; Nov 29–Dec 2)

| Before close | Right | Average price paid | Profit per $1 contract (SE) |
|---|---|---|---|
| 12:00 | 60.1% | 66.0¢ | −7.4¢ (2.8) |
| 8:00 | 71.8% | 75.0¢ | −4.4¢ (2.4) |
| 7:00 | 77.1% | 78.2¢ | −2.1¢ (2.4) |
| 5:00 | 78.3% | 81.6¢ | −4.2¢ (2.2) |
| 3:00 | 87.1% | 87.1¢ | −0.6¢ (1.9) |
| 1:00 | 95.6% | 94.6¢ | +0.7¢ (1.3), not significant |

The confident early picks have the same problem. At 1 minute in, the top 10% were right 67% of the time on the test and cost 80¢ (−14.4¢ per contract). At 3 minutes in, the top 10% were right 89% and cost 88¢ (+0.2¢). (At the exact opening second the book is still forming and the average ask was 70¢, so buying blindly at the open is very costly.)

## Why 75% at the start is out of reach
The target is set from the last minute of the previous window, so at the open BTC is essentially at the target. Over the next 15 minutes it is about as likely to finish up as down. The only signals are slight momentum in the index (variance ratio ≈ 1.3 at 30 s) and the small gap between the current price and the 60-second average target. Together they are worth about 4 points above a coin flip. Any model claiming 75% at the open on held-out data would be making more per trade than any known trading firm. When such claims appear, the usual causes are information leaking from the future into the test, or very small samples.

## Using it for a guess-and-log tracker
If the goal is a tracker that logs a guess for every window with its probability of being right, the model file does that. The honest numbers to show next to it are the ones above: about 54% at the open, about 75% after roughly 8 minutes. Logging the guess at the open and at, say, 7 minutes left would show both on the spreadsheet.
