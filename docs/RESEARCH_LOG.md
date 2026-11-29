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

**Variants tried so far:** 3 (volatility windows, research data only). Holdout P evaluations: 0.

**Holdout result:** —
