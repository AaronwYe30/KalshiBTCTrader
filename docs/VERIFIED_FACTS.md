# Verified Facts — Stage 0

All facts retrieved **2026-11-28** unless noted. Status key:
- **Verified (docs)** — stated in official Kalshi docs or the live API response.
- **Verified (API)** — observed in a live public API response for KXBTC15M.
- **Pending script** — to be confirmed by `scripts/stage0/` output (see `data/stage0/REPORT.md`).
- **Pending demo** — can only be confirmed by placing demo orders (Stage 6). Must be resolved before any order code is trusted.
- **Open** — not answered by docs; treat as a risk.

Kalshi docs change frequently. Re-check anything here before relying on it in code, and update this file with the new date.

---

## 1. Contract: series KXBTC15M

| # | Fact | Status | Source |
|---|---|---|---|
| 1.1 | Series `KXBTC15M`, title "BTC 15 min", `frequency=fifteen_min`, category Crypto, settlement source CF Benchmarks. | Verified (API) | `GET /series/KXBTC15M` |
| 1.2 | Contract terms: generic CRYPTO template at `https://assets.kalshi.com/contract_terms/CRYPTO.pdf`; product certification `https://assets.kalshi.com/regulatory/product-certifications/CRYPTO.pdf`. The template has no 15-minute-specific wording; market-level `rules_primary`/`rules_secondary` carry the specifics. | Verified (docs) | series response; CRYPTO.pdf |
| 1.3 | `rules_primary` (example market KXBTC15M-26NOV261300-00): resolves Yes if the 60-second average of BRTI before the close time is at least the 60-second average before the open time. | Verified (API) | `GET /markets?series_ticker=KXBTC15M&status=open` |
| 1.4 | `rules_secondary`: settlement price is CF Benchmarks RTI; sixty RTI prices collected in the last minute, averaged, **rounded to two decimal places**. | Verified (API) | same |
| 1.5 | `strike_type=greater_or_equal` (tie ⇒ YES); `floor_strike` = target (e.g. 60361.47); `custom_strike.round_digits="2"`. | Verified (API) | same |
| 1.6 | Timing on example market: `open_time` 17:45Z, `close_time` 18:00Z, `expected_expiration_time` close + 5 min, `latest_expiration_time` close + 7 days, `settlement_timer_seconds=1`, `can_close_early=true`. | Verified (API) | same |
| 1.7 | Market lives on `exchange_index=2` (exchange shard 2). Orders and balances are per shard; an unfunded shard returns `insufficient_shard_balance`. | Verified (API + docs) | market response; Order Errors page |
| 1.8 | Contract template: "If no data is available or incomplete on the Expiration Date at the Expiration Time, then affected strikes resolve to No." Revisions after Expiration are excluded. Outcome may go to Market Outcome Review (Rule 6.3(d)); Settlement Date no later than the day after Expiration unless under review. | Verified (docs) — **applicability of the template's "resolve to No" clause to 15-min markets is Open** | CRYPTO.pdf |
| 1.9 | Target published after the opening window: new markets show `no_sub_title` "Target price: TBD"; strike fields arrive via `market_lifecycle_v2` `metadata_updated` (`floor_strike`, `custom_strike`, `yes_sub_title`). | Verified (API + docs) | market response; lifecycle channel page |
| 1.10 | **Settlement window = the 60 whole-second BRTI values stamped T−60 s, T−59 s, …, T−1 s, i.e. `[T−60 s, T)`; simple mean rounded half-up to 2 decimals.** Reproduced 8/8 expiration values and 8/8 targets from CF history (s04), and the live market KXBTC15M-26NOV282215-15 (expiration 59368.32) exactly from our own live 1 Hz capture. Using all 5 Hz ticks or `(T−60,T]` does not match. **Large-scale confirmation (2026-11-29): 6,410 / 6,410 settled markets (2026-09-23 → 2026-11-29) reproduced exactly from CF history** (`kbot build-labels`), plus 40 / 40 from the owner's live capture. This **contradicts** the docs' `(close−60000, close]` description. | **Verified (s04, s03)** | s04 report; s03 brti run; `GET /markets/KXBTC15M-26NOV282215-15` |
| 1.11 | **A market's target equals the previous market's expiration value**: 598/598 consecutive pairs matched exactly (2026-11-22 to 11-29). Same window, same computation. The target is therefore known the moment the previous market closes. | Verified (API, s02) | s02_settled_markets.json |
| 1.12 | Sample of 600 settled markets: 298 YES / 302 NO, 0 exact ties; `result` always consistent with `expiration_value ≥ floor_strike`. | Verified (API, s02) | s02 |
| 1.13 | Settlement delay (settlement_ts − close): min 1.2 s, median 4.2 s, p99 6.3 s, **max 2.1 h** (one outlier). Capital can be locked well beyond the typical few seconds. | Verified (API, s02) | s02 |

## 2. Prices, quantities, order book

| # | Fact | Status | Source |
|---|---|---|---|
| 2.1 | Prices are `*_dollars` fixed-point strings, up to 4 decimals; counts are `*_fp` strings, 0–2 decimals in, always 2 out, min 0.01 contracts. Fee intermediates to 6 decimals. | Verified (docs) | `getting_started/fixed_point_migration` |
| 2.2 | `price_ranges` is the source of truth for valid prices; off-grid prices rejected (`invalid_price`). `price_level_structure` is a label only. Structure can change; `price_level_structure_updated` lifecycle event delivers new ranges. | Verified (docs) | same |
| 2.3 | KXBTC15M currently `tapered_deci_cent`: step 0.001 on [0, 0.10) and [0.90, 1.00]; step 0.01 on [0.10, 0.90). | Verified (API) | market response |
| 2.4 | `tick_size` deprecated (removal scheduled); `liquidity_dollars` removed 2026-10-01. Use `yes_bid_size_fp`/`yes_ask_size_fp`. | Verified (docs) | changelog |
| 2.5 | Order book channel gives YES-side and NO-side **bid** levels. By default NO levels are in **no-leg pricing** (0.30 = "no at 30¢" = "yes at 70¢"). `use_yes_price: true` reports NO levels in yes-leg pricing. **The default will flip to true in a future release** — always set it explicitly. | Verified (docs) | `getting_started/order_direction` |
| 2.6 | Direction vocabulary: `outcome_side` (`yes`/`no`) ≡ `book_side` (`bid`/`ask`); buying NO and selling YES are both `outcome_side=no` / `book_side=ask`. Legacy `side`, `action`, `is_yes` deprecated. | Verified (docs) | same |
| 2.7 | **Price scale on orders for a NO buy is not stated explicitly.** Docs: "`outcome_side` … does not change the order's price" and an order at `p` with `outcome_side=no` matches an order at the same `p` with `outcome_side=yes`. Order responses carry both `yes_price_dollars` and `no_price_dollars`. | **Pending demo — blocking for order code** | same; Get Orders |
| 2.10 | **Order-book reconstruction verified against Kalshi's `ticker` channel** (Stage 2, 2026-11-29): with `use_yes_price=false`, YES ask = 1 − best NO bid reproduced the ticker's yes_bid/yes_ask in 99.84% of 1,930 checks at the ticker's exchange timestamp and 100% within ±1 s; 0 sequence gaps across 4 markets. The ticker shows an empty side as bid `0.0000` / ask `1.0000`. | Verified (Stage 2 validator) | `kbot validate-books` on recorded data |
| 2.11 | Order-book deltas carry `ts_ms` (exchange time); snapshots do not. The `ticker` channel lags the book during fast markets, so comparisons must use exchange time, not receive time. | Verified (recorded data) | raw files |
| 2.8 | `orderbook_snapshot`/`orderbook_delta` carry `clock`, an increasing integer (e.g. 28889856793 → …795), plus `ts_ms`. Meaning undocumented; record it, don't rely on it. | Open | changelog; s03 |
| 2.9 | Observed default (no `use_yes_price`): snapshot fields `yes_dollars_fp` / `no_dollars_fp` as `[price, size]`; deltas `price_dollars`, `delta_fp`, `side` (`yes`/`no`) in no-leg pricing for NO. Trades carry both `yes_price_dollars` and `no_price_dollars`, `taker_outcome_side`, `taker_book_side`. | Verified (s03) | s03 raw |
| 2.12 | REST order book: `GET /markets/{ticker}/orderbook?depth=N` (`depth` 0 = all levels, 1–100) returns `{"orderbook_fp": {"yes_dollars": [[price, count], …], "no_dollars": […]}}` — **bids only**, each level two fixed-point strings, sorted ascending by price so the **best bid is last**; YES ask = 1 − best NO bid, NO ask = 1 − best YES bid ("a yes bid at 7¢ is the same as a no ask at 93¢"). The page lists a 401 response, so calls are signed with the read-only key when available. Used by `kbot overnight-paper` (D-045). | Verified (docs, 2026-12-04) | `api-reference/market/get-market-orderbook`; `getting_started/orderbook_responses` |

## 3. Order API

| # | Fact | Status | Source |
|---|---|---|---|
| 3.1 | V2 create: `POST /portfolio/events/orders`. Required `ticker`, `side` (`bid`=buy YES / `ask`=sell YES), `count` (string), `price` (string), `time_in_force` (`fill_or_kill`/`good_till_canceled`/`immediate_or_cancel`), `self_trade_prevention_type` (`taker_at_cross`/`maker`). Optional `client_order_id`, `expiration_time` (Unix s, with GTC), `post_only`, `reduce_only` (IOC only), `cancel_order_on_pause`, `order_group_id`, `subaccount`, `exchange_index`. | Verified (docs) | `api-reference/orders/create-order-v2` |
| 3.2 | Response: `order_id`, `client_order_id`, `fill_count`, `remaining_count`, `average_fill_price`, `average_fee_paid`, `ts_ms`. | Verified (docs) | same |
| 3.3 | Legacy `/portfolio/orders` mutation endpoints deprecated (June 2026) and cost 10× tokens. | Verified (docs) | changelog |
| 3.4 | Duplicate `client_order_id`: 409 `order_already_exists` **while the first order is open**; protection ends after fill/cancel/expiry. Guidance: unique ID per order, never reuse; after 408/5xx/timeout/disconnect the outcome is unknown — check via `user_orders` WS or Get Orders, allowing read delay; resubmit only once known not to have taken effect. | Verified (docs) | `getting_started/order_errors` |
| 3.5 | `GET /portfolio/orders` has **no `client_order_id` filter** (filters: ticker, event_ticker, status, min_ts/max_ts, subaccount, exchange_index, cursor). Statuses: `resting`, `canceled`, `executed`. | Verified (docs) | `api-reference/orders/get-orders` |
| 3.6 | Error codes: `trading_is_paused` (409; cancels/decreases allowed), `exchange_is_paused` (409; nothing allowed), `market_inactive` (409), `insufficient_balance` (400), `insufficient_shard_balance` (404), `invalid_price` (400), post-only cross (400 `invalid_order`), `too_many_requests` (429). | Verified (docs) | same |
| 3.7 | Order groups: `contracts_limit` 1–1,000,000 over a **rolling 15-second filled-volume window**; on trigger all resting orders in the group are cancelled and new orders rejected until reset. Scoped to subaccount + exchange index. | Verified (docs) | `getting_started/order_groups` |
| 3.8 | Other endpoints exist: cancel, batch cancel (2 tokens/order), cancel all, amend, decrease, get order queue position. | Verified (docs) | docs index |
| 3.9 | Whether amend loses queue priority; actual duplicate-ID behavior after fill; post-only behavior. | Pending demo | — |

## 4. WebSocket

| # | Fact | Status | Source |
|---|---|---|---|
| 4.1 | Hosts (dedicated, recommended): prod `wss://external-api-ws.kalshi.com/trade-api/ws/v2`, demo `wss://external-api-ws.demo.kalshi.co/trade-api/ws/v2`. Shared hosts still supported. **Fill and order updates use separate hosts**: prod `wss://user-ws.kalshi.com/trade-api/ws/v2`, demo `wss://user-ws.demo.kalshi.co/trade-api/ws/v2`. | Verified (docs) | `getting_started/api_environments` |
| 4.2 | Handshake auth uses the same signing headers. Server pings every 10 s (body `heartbeat`); client must pong. No idle timeout documented. | Verified (docs) | websocket pages |
| 4.3 | `orderbook_delta`: snapshot then deltas, `sid` + monotonic `seq`. | Verified (docs) | orderbook page |
| 4.4 | `market_lifecycle_v2`: `seq` on all messages; **no ticker filter** (receives all markets); event types `created`, `activated`, `deactivated`, `close_date_updated`, `determined`, `settled`, `price_level_structure_updated`, plus `metadata_updated`; also `event_lifecycle` and **`event_fee_update`** (per-event fee overrides). | Verified (docs) | lifecycle page |
| 4.5 | `fill` channel: **no `seq`**; dedupe on `trade_id`; fields `order_id`, `client_order_id`, `market_ticker`, `exchange_index`, `yes_price_dollars`, `count_fp`, `post_position_fp`, `fee_cost`, `outcome_side`, `book_side`, `is_taker`, `ts_ms`. No replay guarantee documented. | Verified (docs) | user-fills page |
| 4.6 | `cfbenchmarks_value` (auth): BRTI ~1/s; fields `received_at`, raw CF frame, `avg_60s_data` (trailing over `[source_ts−60000, source_ts)`), and during the final minute before a quarter-hour close `last_60s_windowed_average_15min` over `(close−60000, close]`. Out-of-order/duplicate upstream timestamps dropped. `cfbenchmarks_value_5hz`: up to 5/s for BTC. | Verified (docs) | cfbenchmarks pages |
| 4.7 | 240 s sample (2026-11-29 00:04–00:08Z, one market): orderbook ≈ **557 msg/s**, trades ≈ 44/s, ticker ≈ 1/s, BRTI 1 Hz (median 1001 ms, max 1220 ms), 5 Hz (median 200 ms, max 278 ms), `market_lifecycle_v2` ≈ 5.8/s (all series). **0 seq gaps, 0 duplicates.** `seq` present on orderbook, trade, cfbenchmarks and lifecycle; not on ticker. | Verified (s03) | REPORT.md |
| 4.8 | Raw volume ≈ 14.6 MB/min uncompressed (≈ 21 GB/day if recording everything). The recorder needs batched, compressed writes and disk planning. | Verified (s03) | ws_sample file size |
| 4.9 | `avg_60s_data.window_size` was 0 on the first tick after subscribing, so the trailing average appears to be built from ticks delivered on this subscription. Don't rely on it after (re)connects; compute averages from our own captured ticks. | Verified (s03), interpretation Open | s03 raw |
| 4.10 | Final-minute field `last_60s_windowed_average_15min` appears for 60 messages starting at T−60 s (`window_start_ts_ms` = T−60 s, `window_end_ts_exclusive` growing to T, `window_size` 1→60). **Its final value (59368.186) did not equal the official expiration value (59368.32)**, although our own mean of the same 60 1 Hz ticks did. Do not use this field for settlement or modeling. | Verified (s03) | s03 brti run |
| 4.12 | 1 Hz and 5 Hz feeds agree exactly at whole-second timestamps (0 disagreements in the window); no missing seconds in a 6-min sample; 1 Hz inter-arrival median 1008 ms, max 1360 ms; 5 Hz median 200 ms, max 358 ms. The light (BRTI-only) connection had no disconnects. | Verified (s03) | s03 brti run |
| 4.14 | `ok` replies (to a repeated subscribe or to `update_subscription`) and `unsubscribed` replies carry the subscription's `sid` and consume a number in its `seq` sequence. A consumer that skips control messages sees false gaps. | Verified (recorded data) | control files |
| 4.15 | `update_subscription` with `delete_markets` removes one market from a shared sid; the other markets keep streaming (verified minute by minute across the 23:45 close). | Verified (trial 2) | DECISIONS D-018 |
| 4.13 | A heavy connection (orderbook + trades + all-series lifecycle) was reset by the server ~53 s before a close while traffic was ~2,000 msg/s and our reader processed messages inline. Likely slow-consumer disconnect. Recorder must read without blocking, and should separate heavy channels from BRTI. Re-test with the v2 reader (`--mode full`). | Verified (s03 run 2), cause Open | ws_sample_1795920199 |
| 4.11 | Market is heavily traded: ~1.69 M contracts volume and ~1.14 M open interest mid-window; thousands of contracts at top of book. Expect professional market makers. | Verified (s03 ticker) | s03 raw |

## 5. Authentication and keys

| # | Fact | Status | Source |
|---|---|---|---|
| 5.1 | Headers `KALSHI-ACCESS-KEY`, `KALSHI-ACCESS-TIMESTAMP` (**milliseconds**, must be within **30 s** of Kalshi's clock), `KALSHI-ACCESS-SIGNATURE` (base64). Message = timestamp + METHOD + path from `/trade-api/...` with query string stripped. | Verified (docs) | `getting_started/api_keys` |
| 5.2 | RSA: RSA-PSS, SHA-256, MGF1-SHA-256, salt = 32 bytes. Ed25519: sign message bytes (the API keys page now calls Ed25519 "recommended"; RSA is still the default). Detect key type from the parsed key, not the PEM header. | Verified (docs) | same |
| 5.3 | Keys have **scopes** set at creation (`read`, `write`, `write::trade`, `write::transfer`, …); omitted scopes = read + write (full access). Out-of-scope requests return 403. | Verified (docs) | same |
| 5.4 | Subaccounts: API-only; creating one needs the **Advanced** API tier (available via the upgrade endpoint); keys can be restricted to one subaccount (trade that subaccount only, no transfers). Subaccounts 1–63. | Verified (docs) | `getting_started/subaccounts`, sub_users_vs_subaccounts |
| 5.5 | Both keys authenticate (demo and prod, RSA). **Both have `read` + `write` scopes.** REST round trip from the owner's Mac: prod p50 39.6 ms (min 37 ms), demo p50 79.4 ms. WS `sending_ts → receive` median 19 ms, which also implies the local clock is within a few ms of Kalshi's (the Date-header offset estimate has 1 s resolution and is not meaningful). | Verified (s01, s03) | REPORT.md |

## 6. Reference data access

| # | Fact | Status | Source |
|---|---|---|---|
| 6.1 | CF Benchmarks REST passthrough: `/trade-api/v2/cfbenchmarks/values` and `/trade-api/v2/cfbenchmarks/history/values` (`id=BRTI`, `timespan`, `timestamp`, `maxResolution`). Tick-level history. **Requires a specific entitlement** (contact Kalshi on authorization error). **50 read tokens per call** (≈4 calls/s on Basic). History depth undocumented. No licensing terms stated. | Verified (docs) | `cfbenchmarks/rest-passthrough` |
| 6.2 | **Our account has CF history access.** `GET /cfbenchmarks/history/values?id=BRTI&timespan=HOUR&timestamp=<ISO_INSTANT>`: timestamp must be ISO_INSTANT (`2024-01-01T00:00:00.000Z`) and **hour-aligned** for `HOUR` (non-aligned → 400); returns the hour starting at `timestamp`, 18,000 ticks at 200 ms (5 Hz). Response wrapped as `{"data": {"serverTime", "payload": [{"time": ms, "value": "…"}]}}`. History depth: **at least 1,024 days** (`kbot cf-depth`, 2026-11-28; deepest point tested). | Verified (s04, cf-depth) | s04 report; cf-depth |

## 7. Fees

| # | Fact | Status | Source |
|---|---|---|---|
| 7.1 | KXBTC15M series: `fee_type=quadratic`, `fee_multiplier=1`. | Verified (API) | series response |
| 7.2 | General taker fee `round_up(0.07 × C × P × (1−P))`; maker fee `0.0175` multiplier only on series with maker fees. Fee type "quadratic" vs "quadratic with maker fees" suggests **KXBTC15M charges taker fees only**. | Likely — confirm from first demo/live fills | fee schedule; series response |
| 7.3 | Per-fill rounding with per-order accumulator and rebates (see SPEC §3.6). | Verified (docs) | `getting_started/fee_rounding` |
| 7.4 | Fees can be overridden per event (`event_fee_update`). The fee model must read the event's override if present. | Verified (docs) | lifecycle page |

## 8. Rate limits, schedule, data tiers

| # | Fact | Status | Source |
|---|---|---|---|
| 8.1 | Basic tier: 200 read / 100 write tokens/s; default 10 tokens/request; balance endpoint own bucket (1/s Basic/Advanced). Orders on shards ≥1 use **per-shard write buckets** (KXBTC15M is shard 2). 429 has no `Retry-After`. WS: 200 concurrent connections on Basic. | Verified (docs) | `getting_started/rate_limits` |
| 8.2 | Maintenance: Thursdays 03:00–05:00 ET trading pause; rare exchange pauses; expect WS disconnects. | Verified (docs) | `getting_started/maintenance_and_pauses` |
| 8.3 | Historical tier: `GET /historical/cutoff`; older data via `/historical/*`. Current cutoffs: markets/trades/positions 2026-09-29, orders 2026-11-14. | Verified (docs, s02) | s02_historical_cutoff.json |
| 8.4 | REST user data lags exchange events by an unspecified delay; `GET /exchange/user_data_timestamp` reports `as_of_time`. | Verified (docs) | api-reference |
| 8.5 | Kalshi does not appear to offer historical order-book depth. | Open (no endpoint found) | docs index |

## 9. Demo environment

| # | Fact | Status | Source |
|---|---|---|---|
| 9.1 | `demo.kalshi.co`, separate credentials, mock funds; market behavior may not reflect production. REST `https://external-api.demo.kalshi.co/trade-api/v2`. | Verified (docs) | `getting_started/demo_env` |
| 9.2 | Whether KXBTC15M is listed on demo with usable liquidity. | Pending script (s02 could be extended) / Stage 6 | — |

---

## 10. Exchange spot feed: Coinbase Exchange (D-031)

Retrieved 2026-11-30 from https://docs.cdp.coinbase.com/exchange/websocket-feed/overview and https://docs.cdp.coinbase.com/exchange/websocket-feed/channels.

- **10.1** Public market-data endpoint `wss://ws-feed.exchange.coinbase.com`; no authentication needed for `ticker` and `heartbeat` (the docs mark only full, user, level2, level3 and balance as requiring auth).
- **10.2** A `subscribe` message must be received within 5 s of connecting, or the server disconnects.
- **10.3** `ticker`: a message per match (cascading matches batched) with `sequence`, `product_id`, `price`, `best_bid`, `best_bid_size`, `best_ask`, `best_ask_size`, `side`, `time`, `trade_id`, `last_size` (plus 24 h/30 d stats).
- **10.4** `heartbeat`: once per second per product with `sequence`, `last_trade_id`, `product_id`, `time`.
- **10.5** Sequence numbers are per product and increase by one per message across all channels, so a single channel's sequence jumps by design. The servers can drop messages and messages can arrive out of order. No connection or subscription rate limits are stated; no client ping is required.
- **10.6** Not yet observed live: message rate and receive latency from the owner's machine. Measure in the first `kbot record-spot` run.

## Contradictions with `docs/SPEC.md` (proposed edits)

1. **§9.1 "query by `client_order_id`"** — no such filter exists. Change to: resolve unknown orders from the `user_orders` WS stream and/or `GET /portfolio/orders?ticker=…&min_ts=…`, matching `client_order_id` locally, after `user_data_timestamp` passes the submit time.
2. **§3.3 order book "YES bids and NO bids only; YES ask = 1 − best NO bid"** — true only in default no-leg pricing. Add: always subscribe with an explicit `use_yes_price` value and record it with the raw data.
3. **§3.3 / §6 order mapping** — add: the price scale for NO orders is unconfirmed (fact 2.7); the canonical mapping function is blocked until verified in demo.
4. **§3.4 user-data channels** — fills/orders WS use a **separate host** (`user-ws.*`). The recorder/engine need two connections.
5. **§3.1 settlement** — add: rounding to 2 decimals (fact 1.4); `can_close_early=true`; template "no data ⇒ No" clause (fact 1.8) as an open risk; target published late via `metadata_updated` (fact 1.9).
6. **§3.6 fees** — add per-event fee overrides (fact 7.4) and "taker-only, pending confirmation" (fact 7.2).
7. **§3.5 rate limits** — add per-shard write buckets and shard funding (facts 1.7, 8.1).
8. **§8 capital isolation** — subaccounts require the Advanced tier; use a subaccount-restricted key for the live pilot.
9. **§5.1** — the closing average is rounded to 2 decimals before comparison, so the model should compute `P(round2(A) ≥ K)`.
10. **§4.3 / §6 target validation** — simplify: target = previous market's expiration value (fact 1.11). Validate `floor_strike` against our own computed closing average of the previous market.
11. **§10.1 storage** — plan for ~14.6 MB/min raw (fact 4.8); compress (zstd) and consider sampling the order book (e.g. snapshots every N s plus deltas only for the near-touch levels) if disk is a problem. Owner decision.
12. **§3.4** — don't use Kalshi's `avg_60s_data` or `last_60s_windowed_average_15min` as truth (facts 4.9, 4.10); compute from 1 Hz ticks.
14. **§3.1 / §5.1 window** — replace `(close−60000, close]` with the verified `[T−60 s, T)` whole-second window (fact 1.10). In the final minute, the known part of the average is the whole-second ticks already published.
15. **§7.1 data reality** — CF history gives official tick-level BRTI for labels and features before our recorder starts (fact 6.2). Measure history depth in Stage 1.
16. **§4.2 recorder** — keep BRTI on its own light connection; heavy order-book traffic bursts to ~2,000 msg/s before closes (facts 4.12, 4.13).
13. **§8** — the production key has write scope; replace it with a read-only key for Stages 1–6 (D-005).
