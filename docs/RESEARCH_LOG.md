# Research log (pre-registration)

Every hypothesis is written here **before** it is evaluated on a holdout (SPEC §7.2, `docs/HOLDOUT.md`).
Never edit an entry after its holdout result is known; append a new entry instead. Count every variant tried.

---

## H-001 — Model 0 predicts outcomes better than the market price

**Registered:** 2026-11-29, by the owner. **Status:** registered, not yet evaluated.
**Holdout:** P (markets closing 2026-11-01 → 2026-11-28, UTC). **Research data:** markets closing 2026-09-23 → 2026-10-31.

**Model:** Model 0 (`src/kbot/models/model0.py`, SPEC §5.1): zero-drift Brownian motion on BRTI, exact discrete
variance of the 60-value settlement average, P(YES) = P(round2(A) ≥ K). Inputs at checkpoint time t only
(BRTI values with time ≤ t; target K; whole-second window values already published).

**Volatility (selected on research data only):** σ = realized volatility of 1 Hz BRTI over a trailing window
W ∈ {5, 15, 60} minutes ending at t. **Selection rule:** on the research period, pick the W with the lowest
mean log loss across all five checkpoints pooled; ties → 15 min. Only the selected W is evaluated on Holdout P.

**Market benchmark:** the last KXBTC15M trade price (YES price) for the same market at or before t.
Checkpoints with no trade in the preceding 60 s are excluded for both model and market.
*Known weakness:* a trade price is noisier than the true mid, which favours the model; read results with that in mind.

**Checkpoints:** 600, 300, 120, 60 and 30 seconds before close, every market with complete data.

**Metric:** per checkpoint, mean log loss of the market minus mean log loss of Model 0 (positive = model better).
Probabilities clipped to [0.001, 0.999] for both.

**Pass rule:** H-001 passes if, for **at least one** checkpoint, the 99% confidence interval of that difference is
entirely above 0. Confidence intervals by **day-block bootstrap** (resample whole UTC days, 10,000 resamples).
99% instead of 95% compensates for testing 5 checkpoints.

**What a pass means:** the model predicts better than the market price at that horizon. It does **not** imply
profit; that requires a separate hypothesis on Holdout E with spread, fees, latency and fill modelling.

**Volatility selection (research data, 2026-11-29):** mean pooled log loss 5 min 0.28329, **15 min 0.27913**, 60 min 0.27986 → **W = 15 min** fixed for the Holdout P evaluation. Output: `data/derived/h001/research_20261129T164329Z.json`.

**Research-period comparison (not the H-001 result), W = 15 min, 3,695–3,696 markets / 39 days per checkpoint:**
diff (market LL − model LL) and 99% day-block CI: 600 s −0.00177 [−0.00719, 0.00307]; 300 s −0.01423 [−0.02103, −0.00767];
120 s −0.02678 [−0.03748, −0.01667]; 60 s −0.02290 [−0.04265, −0.00771]; 30 s −0.00101 [−0.00644, 0.00400].
Model 0 did not beat the last trade price at any checkpoint on research data, and was significantly worse at 300, 120 and 60 s.

**Variants tried so far:** 3 (volatility windows, research data only). Holdout P evaluations: 0.

**Holdout result (2026-12-01, Holdout P, 2656 markets):** **FAIL** at 99.0%.  
600 s: n=2656, days=28, diff=-0.00012 [-0.00476, 0.00459]  
300 s: n=2656, days=28, diff=-0.00746 [-0.01437, -0.00086]  
120 s: n=2656, days=28, diff=-0.01460 [-0.02671, -0.00450]  
60 s: n=2656, days=28, diff=-0.00016 [-0.00456, 0.00451]  
30 s: n=2656, days=28, diff=-0.00175 [-0.00530, 0.00183]

---

## H-002 — Model 0 with a realistic (fat-tailed) move distribution beats the market price

**Registered:** 2026-11-29, by the owner. **Status:** registered, not yet evaluated.
**Holdout:** P (markets closing 2026-11-01 → 2026-11-28). This is the **second** hypothesis on Holdout P.
**Motivation (research data only):** H-001 research run showed Model 0 unbiased overall but overconfident in
strong calls (e.g. at 600 s, predictions ≥ 90% averaged 95.2% but won 92.5%), consistent with Gaussian tails
being too thin.

**Model:** Model 0's conditional mean m and standard deviation s of the settlement average A (same inputs, no
look-ahead, volatility window fixed at **15 min** from H-001's selection). Only the distribution of the
standardized error z = (A − m)/s changes. P(YES) = P(A ≥ K − 0.005) under the candidate distribution.

**Candidates (all fitted on research data only):**
- **A — Student-t:** z ~ t(ν) scaled to unit variance; ν fitted by maximum likelihood, one ν per checkpoint.
- **B — Empirical:** empirical CDF of realized z per checkpoint (linear interpolation; tails beyond the data
  extended with the most extreme observed values).
- **C — Recalibration:** logistic (Platt) recalibration of Model 0's P(YES), logit(p') = a + b·logit(p), one (a, b)
  per checkpoint.

**Selection (research data only):** fit each candidate on markets closing 2026-09-23 → 2026-10-20; compute mean
log loss pooled over the five checkpoints on markets closing 2026-10-21 → 2026-10-31; the lowest wins (ties →
B, then A). Refit the winner on all research data (2026-09-23 → 2026-10-31) and freeze its parameters before
the holdout evaluation.

**Benchmark, checkpoints, metric, bootstrap:** identical to H-001 (last trade YES price in the 60 s before t;
600/300/120/60/30 s; mean log loss market − model; probabilities clipped to [0.001, 0.999]; day-block
bootstrap, 10,000 resamples).

**Pass rule:** for at least one checkpoint, the **99.5%** confidence interval of (market LL − model LL) is
entirely above 0. (Stricter than H-001's 99% because this is a second test on the same holdout.)

**What a pass means:** better prediction than the last trade price at that horizon. Not profit; profitability
needs a separate hypothesis on Holdout E.

**Selection (research data, 2026-11-29):** fit 2026-09-23→10-20 (13,280 rows), validate 2026-10-21→10-31 (5,200 rows).
Validation mean log loss: A 0.27862, B 0.27712, **C 0.27705 → selected C (Platt recalibration)**. For reference, plain
Model 0 scored **0.27664** — lower than every candidate: the tail/overconfidence correction learned in early October did
not carry over to late October. Fitted on the fit period: A ν = 2.75–5 by checkpoint (fat tails confirmed); C b = 0.75–0.94
(shrinks extreme probabilities).
Selected C (fit-period parameters) vs market on the validation period, 99.5% day-block CI (11 days, 1,040 markets):
600 s −0.00105 [−0.01379, 0.00754]; 300 s −0.01143 [−0.02414, 0.00138]; 120 s −0.02092 [−0.03967, −0.00085];
60 s −0.01622 [−0.02841, −0.00112]; 30 s −0.00152 [−0.00758, 0.00511]. Not the H-002 result.
**Pending:** refit C on all research data and freeze (`kbot h002-research`) before the Holdout P evaluation.

**Variants tried so far:** 3 candidates (selection on research validation data). Holdout P evaluations: 0.

**Holdout result (2026-12-01, Holdout P, 2656 markets):** **FAIL** at 99.5%.  
600 s: n=2656, days=28, diff=0.00237 [-0.00201, 0.00692]  
300 s: n=2656, days=28, diff=-0.00558 [-0.01162, 0.00080]  
120 s: n=2656, days=28, diff=-0.01399 [-0.02580, -0.00403]  
60 s: n=2656, days=28, diff=-0.00226 [-0.00709, 0.00286]  
30 s: n=2656, days=28, diff=-0.00235 [-0.00654, 0.00243]  
Frozen model: candidate C (/Users/aaronye/Documents/Projects/KalshiBTCTrader/data/derived/h002/frozen_20261129T171313Z.json).
