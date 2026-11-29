# Settlement Specification — KXBTC15M

Version 0.2 (Stage 0), 2026-11-28. Items marked **[OPEN]** must be closed by Stage 0 script output or later evidence before any code depends on them. See `docs/VERIFIED_FACTS.md` for sources.

## 1. Definition

For a market `M` with open time `O` and close time `T` (UTC, from the API — never parsed from the ticker):

- `K` (target) = simple average of the CF Benchmarks **BRTI** values in the 60 seconds before `O`, rounded to 2 decimals. Published as `floor_strike`. **Verified: K equals the previous market's expiration value** (598/598 pairs, s02), so K and A use the identical window computation.
- `A` (expiration value) = simple average of the 60 BRTI values in the 60 seconds before `T`, rounded to 2 decimals. Published as `expiration_value`.
- **Result = YES iff `A ≥ K`** (`strike_type=greater_or_equal`); ties resolve YES.
- Payout: $1.00 per net contract on the winning side; only net positions settle.

## 2. Window convention (VERIFIED 2026-11-28)

- The window is the **60 BRTI values stamped on whole seconds T−60 s, T−59 s, …, T−1 s**, i.e. `[T − 60 s, T)`. The value stamped exactly at T is **excluded**; the 5 Hz sub-second values are **excluded**.
- Evidence: 8/8 expiration values and 8/8 targets reproduced from CF Benchmarks history (s04); live market KXBTC15M-26NOV282215-15 reproduced exactly (59368.32) from our live 1 Hz capture (s03). The alternatives `(T−60,T]`, `[T−60,T]` and "all 5 Hz ticks" fail.
- Large-scale check (2026-11-29): **6,410 / 6,410** settled markets from 2026-09-23 to 2026-11-29 reproduced exactly from CF history; 40 / 40 from live capture during the Stage 1 run.
- Kalshi's docs describe `(close − 60000, close]`, and Kalshi's `last_60s_windowed_average_15min` field did not equal the official value. Neither is used.
- Ongoing check: every settled market's expiration value is recomputed (§7). A single mismatch halts trading pending review.

## 3. Rounding and precision

- Average rounded to **2 decimals** (rules_secondary), half-up; consistent with all 9 reproduced values. **[OPEN, minor]** behavior at an exact .xx5 midpoint has not been observed.
- Use `Decimal` throughout. Compare the rounded `A` with `K` as published.
- Modeling consequence: the model estimates `P(round2(A) ≥ K)`; at the 2-decimal level ties are rare but possible and resolve YES.

## 4. Timing and lifecycle

- Observed settlement delay: median 4.2 s after close, p99 6.3 s, max 2.1 h (s02).
- Trading closes at `T`. Example market: `expected_expiration_time = T + 5 min`, `latest_expiration_time = T + 7 days`, `settlement_timer_seconds = 1`.
- `can_close_early = true` — the market can close before `T`; handle `close_date_updated` and stop trading immediately.
- Lifecycle via `market_lifecycle_v2`: `created` → `activated` → (`deactivated` on pause) → `determined` (carries `result`, `settlement_value`) → `settled`.
- Capital stays locked from fill until settlement. Settlement can be delayed by manual review (Market Outcome Review Process).

## 5. Data problems and fallbacks

- Contract template: if data is unavailable or incomplete at expiration, affected strikes **resolve to No**; Kalshi may determine payouts under Rule 6.3(b). **[OPEN]** Applicability to 15-minute markets and what counts as "incomplete" (e.g. 59 ticks).
- CF Benchmarks revisions after expiration are ignored.
- Risk policy until resolved: if our live capture shows BRTI gaps or staleness inside the closing window, treat the market as **untradeable for new orders** and flag the position for manual review.

## 6. Target validation (pre-trade gate)

Before any order in market `M`:
1. `floor_strike` of `M` must equal the published `expiration_value` of the previous market (always true in the sample).
2. Where we captured the window ourselves (60 ticks, no gap > 1.5 s), our computed average must equal it too.
3. Otherwise: no trading in `M`; log a `target_mismatch` event.

## 7. Post-settlement reconciliation

After `determined`/`settled`:
1. Compute `A_local` from captured ticks using the spec convention.
2. Compare with `expiration_value` and `result`; compare payout with position × $1.
3. Any disagreement ⇒ alert, halt new orders, and record in `reconciliation_runs`.

## 8. Change control

Store `rules_primary`, `rules_secondary` and the series `product_metadata` per market with a hash. A changed hash for a new market ⇒ alert and block trading in that market until the owner reviews it.
