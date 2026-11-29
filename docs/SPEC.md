# Kalshi BTC 15-Minute Trading Bot — Project Specification v2 (Local-First)

> **Audience:** Claude Code (implementer) and the project owner.
> **Status:** Supersedes the v1 handoff. Research-first. No live trading without explicit owner authorization.
> **Version:** v2.1 — Stage 0 corrections applied 2026-11-28. Detailed evidence for every fact in §3 is in `docs/VERIFIED_FACTS.md` (source URLs, dates, script output). Re-verify anything marked **[VERIFY]** before relying on it.

---

## 0. How to use this document (instructions to Claude Code)

1. Act as a senior Python trading-systems engineer and quantitative researcher. Correctness, auditability and fail-closed behavior beat sophistication and speed of delivery.
2. **Do not write application code until Stage 0 (§12) is complete** and `docs/VERIFIED_FACTS.md` exists.
3. Work stage by stage (§12). At the end of each stage report: files changed, commands to run, tests run and results, known limitations, and acceptance status against the stage's criteria. Do not start the next stage until the owner accepts the current one.
4. **Never invent** API endpoints, field names, fee rules, settlement rules, or execution guarantees. Your training data likely contains **obsolete** Kalshi API patterns (cent-integer prices, `/login` token auth, legacy `/portfolio/orders` mutations, `trading-api.readme.io` docs). Use only the current official docs at https://docs.kalshi.com (index: https://docs.kalshi.com/llms.txt) and record the page URL and retrieval date for every critical assumption in `docs/VERIFIED_FACTS.md`.
5. Do not use a third-party Kalshi SDK in the trading path. Write a thin, fully tested client against the official docs. Third-party SDKs may be read for reference only.
6. Ask the owner only questions that genuinely block progress. Record every assumption you make in `docs/DECISIONS.md`.
7. Never place real-money orders, never read live-trading credentials, and never change mode to `live` unless the owner explicitly authorizes that specific step in chat.
8. Do not add infrastructure (Redis, Kafka, Kubernetes, message brokers, cloud services, extra databases) without a demonstrated need and owner approval.

---

## 1. Objective and the go/no-go principle

Determine whether a **repeatable, executable, risk-adjusted edge** exists in Kalshi BTC 15-minute markets **after fees, spread, slippage, latency, partial fills, adverse selection and operational risk**, and only then trade it at small size.

The default expectation is **no edge**. These markets have a near-closed-form fair value (§5) and are quoted by professional market makers with low-latency infrastructure. A Python process on a home connection is at a structural latency disadvantage. The project is therefore built so that **the research stage can end the project cheaply** (go/no-go gate, Stage 3) before execution, risk and live infrastructure are built.

Optimize long-run net P&L subject to drawdown and risk-of-ruin limits. Win rate and trade count are diagnostics only.

---

## 2. Local-first delivery

- Everything runs on one ordinary computer: Python backend, local PostgreSQL (Docker Compose), local files for raw data/Parquet/logs/backups, `.env` for secrets (gitignored).
- No AWS, cloud database, hosted broker, Kubernetes or paid service is required for any stage before Stage 8.
- The Python app must be runnable and debuggable directly from a terminal/IDE; Docker Compose is only for Postgres (and optional tooling).
- **Laptops sleep.** The system must detect sleep/wake (wall-clock vs monotonic jump), treat wake as a crash-recovery event, and record collection gaps explicitly (§9 `collection_sessions`). Never imply 24/7 operation.
- **Optional (owner decision):** if data gaps from sleep become a problem, run the recorder on a second always-on local machine (spare PC/Raspberry Pi). This is still local, not cloud.

---

## 3. Verified facts (Stage 0, 2026-11-28)

Summary only; `docs/VERIFIED_FACTS.md` is authoritative and holds sources. Kalshi docs change often — re-check before relying on a fact in code.

### 3.1 Contract (series `KXBTC15M`) — see `docs/SETTLEMENT_SPEC.md`
- One market per 15-minute window, on exchange shard `exchange_index=2`. Never parse times from tickers; use API `open_time`/`close_time` (UTC).
- **YES iff `A ≥ K`** (ties → YES). `A` = mean of the **60 whole-second BRTI values stamped T−60 s … T−1 s** (window `[T−60 s, T)`), rounded half-up to 2 decimals. Verified 9/9 against official values. Kalshi's docs describe `(close−60000, close]`; that is wrong for settlement.
- **Target `K` = the previous market's expiration value** (598/598 consecutive pairs). Published as `floor_strike`, arriving via `market_lifecycle_v2` `metadata_updated`.
- `can_close_early=true`; settlement typically ~4 s after close (max observed 2.1 h).
- **[VERIFY]** The contract template says missing/incomplete data ⇒ "resolve to No". Applicability to 15-min markets is unconfirmed (ask Kalshi support). Until then: no new orders if our capture of the closing window has gaps.

### 3.2 Reference data
- WS `cfbenchmarks_value` (1 Hz, whole-second stamps) and `cfbenchmarks_value_5hz` (200 ms). They agree at whole seconds. **Settlement uses the 1 Hz whole-second values.**
- **Do not use** Kalshi's convenience averages (`avg_60s_data`, `last_60s_windowed_average_15min`): one disagreed with the official value, the other depends on subscription history. Compute averages from captured ticks.
- CF history via `GET /cfbenchmarks/history/values?id=BRTI&timespan=HOUR&timestamp=<ISO_INSTANT>`: our account has access; timestamp must be ISO_INSTANT and hour-aligned; returns the hour starting at `timestamp`, 18,000 ticks at 5 Hz; 50 read tokens per call. History depth: at least 1,024 days (measured 2026-11-28).

### 3.3 Prices, order book and orders
- Prices: `*_dollars` fixed-point strings; counts: `*_fp` strings, min 0.01. Use `Decimal` everywhere. Valid prices come from the market's `price_ranges` (KXBTC15M today: 0.001 steps below 0.10 and above 0.90, 0.01 steps between); it can change via `price_level_structure_updated`.
- Order book: YES-side and NO-side **bid** levels. NO levels default to **no-leg pricing**; `use_yes_price` changes that and Kalshi will flip its default — **always set it explicitly and record it** with raw data.
- Orders: V2 `POST /portfolio/events/orders`; `side` = `bid` (buy YES) / `ask` (sell YES ≡ buy NO); `outcome_side`/`book_side` vocabulary. **[VERIFY — blocks order code]** whether `price` on a NO/`ask` order is in YES or NO terms; resolve with demo orders before writing order construction (D-008).
- Duplicate `client_order_id` ⇒ 409 `order_already_exists` only while the original order is open. `GET /portfolio/orders` has **no `client_order_id` filter**. Error codes include `trading_is_paused`, `exchange_is_paused`, `market_inactive`, `insufficient_shard_balance`, `invalid_price`.
- Order groups limit filled contracts over a rolling 15-second window and cancel the group on trigger.

### 3.4 WebSocket
- Hosts: market data `wss://external-api-ws.kalshi.com/trade-api/ws/v2` (demo `external-api-ws.demo.kalshi.co`); **fills/orders use a separate host** `wss://user-ws.kalshi.com/trade-api/ws/v2` (demo `user-ws.demo.kalshi.co`). REST `https://external-api.kalshi.com/trade-api/v2` (demo `external-api.demo.kalshi.co`).
- Server pings every 10 s. `seq` present on orderbook_delta, trade, cfbenchmarks and market_lifecycle_v2; **not** on fill or ticker.
- Observed load for one KXBTC15M market: ~560 orderbook msg/s mid-window, bursting to **~2,000 msg/s before a close**; a slow reader was reset by the server. Read without blocking and keep BRTI on its own connection.
- `market_lifecycle_v2` has no ticker filter (all series, ~6 msg/s).

### 3.5 Rate limits
- Basic tier: 200 read / 100 write tokens/s; 10 tokens per request by default; CF passthrough 50 tokens; balance endpoint own bucket (1/s). **Per-shard write buckets** for shards ≥1 (KXBTC15M is shard 2). 429 has no `Retry-After`: client-side token bucket + exponential backoff with jitter.

### 3.6 Fees
- Series `fee_type=quadratic`, `fee_multiplier=1`: taker fee `round_up(0.07 × C × P × (1−P))`; **likely no maker fee** (confirm with first demo/live fills). Per-fill rounding with per-order accumulator. **Per-event fee overrides** arrive via `event_fee_update`. Store fee schedules as versioned data; never hardcode.

### 3.7 Exchange schedule and data tiers
- Maintenance: Thursdays 03:00–05:00 ET trading pause; rare exchange pauses; resting orders persist unless `cancel_order_on_pause=true`.
- Historical tier boundary from `GET /historical/cutoff` (currently markets 2026-09-29, orders 2026-11-14). No historical order-book depth is offered.

### 3.8 Credentials (done)
- RSA keys; production key is **read-only** (`read` scope) for Stages 0–6; demo key is read+write. A separate trading key restricted to a dedicated subaccount is created only for Stage 7 (subaccounts require the Advanced API tier).

---

## 4. Architecture

### 4.1 Shape
A **modular monolith** with one **event-driven core** that runs identically in every mode. Only the inputs (event source), the clock, and the venue adapter change.

```
EventSource (live WS/REST | recorded files) ──► Normalizer/Validator ──► State
   (books, BRTI window accumulator, lifecycle, account)
        ──► Features ──► ProbabilityModel ──► Strategy (proposes intents)
        ──► RiskManager (approve/reject, independent) ──► ExecutionGate (mode/kill checks)
        ──► Venue adapter: SimVenue | DemoVenue | LiveVenue
        ──► OrderStateMachine ◄── fills/order updates ──► Reconciler
        ──► Journal (decisions, orders, events) / Monitoring
```

- **Modes:** `backtest`, `replay`, `paper` (live data, SimVenue), `demo` (Kalshi demo exchange), `live`. Mode is set at process start from config and is immutable for the life of the process. Changing mode = restart.
- **Clock abstraction:** no `datetime.now()`/`time.time()` in core logic. Inject a `Clock` (live = wall + monotonic; replay = event-driven).
- **Determinism:** given the same recorded events, config and model artifact, replay must produce byte-identical decisions.
- **A model prediction never places an order. A strategy never calls the venue.** Only the ExecutionGate, after RiskManager approval, can.

### 4.2 Processes (keep it to these)
1. **`recorder`** — two WebSocket connections: a light **reference** connection (`cfbenchmarks_value`, `cfbenchmarks_value_5hz`) and a heavy **market** connection (`orderbook_delta`, `trade`, `ticker`, `market_lifecycle_v2`). Readers never block; frames are written to append-only compressed files by a separate task. Also snapshots market metadata via REST at open and after settlement. Runs independently of the trading engine and should rarely be restarted.
2. **`engine`** — the event-driven core in a single asyncio process; the **single writer** for orders, positions and decisions.
3. **`api`** — FastAPI, read-only views of DB state plus kill-switch endpoints. Not in the trading critical path.
4. **`research`** — scripts/notebooks that read raw files/Parquet/DuckDB. Never writes to trading tables.

### 4.3 Market rollover
A scheduler discovers upcoming KXBTC15M markets (REST + `market_lifecycle_v2`), subscribes before open, and unsubscribes after settlement. Target validation: `floor_strike` must equal the previous market's `expiration_value`, and our own computed closing average of the previous market where we captured it (SETTLEMENT_SPEC §6).

### 4.4 Kill switch (must work without the dashboard)
- Sources: CLI command (`bot kill`), a file flag (`data/KILL`), DB flag via API, OS signal. Any source ⇒ engine stops new orders immediately and sends **Cancel All Orders**; positions are held to settlement unless the owner explicitly chooses to flatten.
- **Exchange-side backstops** (live and demo): every order belongs to an **order group** with a contract limit; every resting order has a short `expiration_time` (never later than market close, default seconds-to-minutes); `cancel_order_on_pause=true`. A sleeping or crashed laptop must not leave orders working.
- **Dead-man switch:** if the engine heartbeat is lost for N seconds (watchdog thread/process), cancel all.

### 4.5 Dashboard
Start minimal: FastAPI serving one static HTML page with polling (mode banner, health, freshness, current market, model vs market, decisions, orders, positions, P&L, kill switch). A React/Next.js dashboard is **optional** and comes only after Stage 5, if wanted. The dashboard is never required to stop trading.

---

## 5. Probability model

### 5.1 Baseline Model 0 (implement first; it is the bar everything else must beat)
Let `K` = target (previous market's expiration value), `T` = close time, `t` = now, `τ = T − t` seconds, `σ` = BRTI volatility per √second (estimated from recent BRTI ticks), zero drift. Settlement value `A` = mean of the 60 whole-second BRTI values at T−60 s … T−1 s, rounded to 2 decimals.

- If `τ > 60 s`: `E[A] ≈ S_t`, `Var[A] ≈ σ²·(τ − 60) + σ²·60/3 = σ²·(τ − 40)` (continuous approximation).
- If `τ ≤ 60 s`: part of the window is known — the whole-second values already published. `E[A] = (Σ published window values + S_t · n_remaining) / 60`, variance from the remaining values only (≈ `σ²·τ³/(3·60²)` continuous; implement the **discrete 60-value** version).
- `P(YES) = P(round2(A) ≥ K)`, initially Gaussian; then test Student-t / empirical residuals for fat tails and jumps.

This is a **hypothesis to validate**, not a proven model. It must be calibrated on recorded data by time-to-close bucket.

### 5.2 Requirements for any model
- Inputs strictly as-of decision time using **local receive timestamps** (not source timestamps) to determine availability.
- Output: `p_yes`, an uncertainty measure (e.g. bootstrap/parameter-uncertainty standard error), data-quality status, model version + artifact hash, input watermark timestamp.
- **Conservative probability** is defined explicitly: `p_yes_cons = p_yes − k·se` for evaluating YES buys and `p_no_cons = (1 − p_yes) − k·se` for NO buys, `k` set in config and validated out of sample.
- **The market is the primary benchmark.** Every model is compared with the market-implied probability (mid and executable prices) on Brier score and log loss, by time-to-close bucket. A model that does not beat the market mid out of sample has no edge, regardless of backtest P&L.
- Extra features (exchange spot lead–lag, order-book imbalance, trade flow, regime filters) are added one at a time and kept only if they improve out-of-sample log loss vs Model 0 and vs market mid.
- ML ensembles (XGBoost etc.) are out of scope until Model 0 + features are evaluated.

---

## 6. Strategy and expected value

Per contract, buying YES at executable YES ask `a_yes`:
`EV_yes = p_yes_cons − a_yes − fee_per_contract(a_yes, qty, maker|taker) − expected_slippage`

Buying NO at executable NO ask `a_no = 1 − best_yes_bid`:
`EV_no = p_no_cons − a_no − fee_per_contract(a_no, qty, …) − expected_slippage`

- Executable prices come from the reconstructed book **at the depth needed for the full quantity** (walk the book), not top of book.
- Internal canonical representation: every intent is expressed as `(outcome ∈ {YES, NO}, action ∈ {BUY, SELL}, qty, limit_price_for_that_outcome)`. A single, exhaustively tested function maps this to the V2 API's YES-leg `side` (`bid`/`ask`) and YES price. No other code builds order payloads.
- Trade only if all are true: settlement spec verified for this market; target validated against local opening average; data fresh and consistent; model valid in its regime; liquidity adequate; `EV > threshold` validated out of sample; risk approval passes; mode/kill gates pass.
- Default action: **NO TRADE**, with a recorded reason for every candidate evaluated.
- Strategy families to research, **in this order and only one at a time**: (1) Model 0 vs taker prices; (2) Model 0 + exchange-spot lead; (3) passive (maker) quoting around Model 0 with an adverse-selection-aware fill model; (4) regime filters. Relative value across other BTC series (e.g. hourly) is deferred — settlement rules differ.
- All time-to-expiry windows and thresholds are research hypotheses stored in config, not constants.

---

## 7. Backtesting and research methodology

### 7.1 Data reality
- Kalshi offers no historical order-book depth. Historical candlesticks and trades cannot reconstruct queue position or fills. **Execution-realistic history begins the day the recorder starts.** Start recording in Stage 1.
- Official tick-level BRTI history is available through the CF passthrough (§3.2), so labels and BRTI features can be built for periods before the recorder started. Every label must reproduce Kalshi's published expiration value exactly. Never substitute exchange spot for BRTI in labels.
- Collection gaps (sleep, outages) are recorded and excluded explicitly. Report coverage by hour-of-day/day-of-week, because sleep gaps bias samples toward daytime regimes.

### 7.2 Validation
- Chronological splits by **day**, walk-forward, and a final holdout that is **locked** (a written date range in `docs/HOLDOUT.md`) and evaluated **once** per pre-registered hypothesis.
- Pre-register each hypothesis in `docs/RESEARCH_LOG.md` (feature set, parameters, threshold, evaluation metric) before looking at holdout results. Count every variant tried; report the count.
- Confidence intervals by **day-level block bootstrap** (consecutive windows share volatility regimes).
- Power analysis before claiming anything: per-contract P&L SD ≈ 0.5 near 50¢; detecting a net edge of 2¢ at ~2σ needs ≈ (2·0.5/0.02)² ≈ 2,500 independent trades. State the required sample in each report.

### 7.3 Execution simulation (needed in Stage 3, not later)
- Taker fills: walk the recorded book at decision time **plus a latency delay** drawn from a measured or assumed distribution; use the book state at arrival, not at decision.
- Maker fills: report **two bounds** — optimistic (filled when a trade prints through your price after your queue position, estimated from book size ahead at placement) and pessimistic (filled only on trade-through by a full tick). Fill probability must be conditional on subsequent price movement (adverse selection).
- **Latency sensitivity curve:** report net EV as a function of assumed latency (e.g. 50, 100, 250, 500, 1000 ms). If the edge disappears at the latency measured from this machine to Kalshi, the answer is no-go.
- Fees via the per-fill rounding model (§3.6), at the intended order size.

### 7.4 Metrics
Net P&L after all costs; EV per trade predicted vs realized (EV realization ratio); Brier/log loss vs market mid; calibration curves by time-to-close; drawdown; capital at risk; fill rate, slippage, partial fills, rejects, cancels; fees as % of gross; everything broken down by time-to-close, volatility regime, spread/liquidity bucket and hour of day; comparison against baselines: never trade, always YES/NO, market mid, Model 0.

### 7.5 Go/no-go gate (end of Stage 3)
Proceed to building execution only if, on the locked holdout: model beats market mid on log loss with a CI excluding zero in at least one pre-registered bucket; net EV > 0 under the pessimistic fill bound **or** under the taker model at measured latency; required sample size reached. Otherwise stop and report.

---

## 8. Risk management

Independent `RiskManager` module; strategy cannot import or bypass it. Every decision returns approve/reject with machine-readable reason codes.

- **Exposure is worst-case loss:** cost basis of open positions **plus** cost of all resting orders if fully filled. Limits per market, aggregate, and per day.
- **Daily loss limit:** realized P&L + worst-case loss of open positions and orders; "day" defined in America/New_York; limit breach ⇒ halt until next day and manual reset.
- **Order sanity:** min/max price band (initially e.g. 0.05–0.95, config), max qty per order, max orders per minute, max cancels per minute, one working order per market per outcome, no new orders within N seconds of close (config; default conservative), no orders during pause/maintenance, no orders if target not validated.
- **Circuit breakers:** consecutive rejects/errors, reconciliation mismatch, stale data, clock offset beyond threshold, WS gap storm, model EV realization ratio drifting below threshold over rolling window, consecutive-loss count.
- **Capital isolation (live):** use a dedicated Kalshi **subaccount** (requires the Advanced API tier) funded only with pilot capital, traded with a key restricted to that subaccount and without transfer scope; separate API keys for demo and live; the production key stays read-only until Stage 7.
- **Shard funding:** KXBTC15M is on shard 2; risk checks use the shard's balance, and `insufficient_shard_balance` is a hard reject.
- **Live enablement** requires all of: `MODE=live` in config, a typed CLI confirmation at startup showing account, subaccount, limits and host, and a time-limited live session (expires daily). Credentials being present never enables live.

---

## 9. Execution and reconciliation

### 9.1 Order state machine (append-only `order_events`)
`INTENT_CREATED → RISK_APPROVED → SUBMITTING → {ACKED_RESTING | ACKED_FILLED | ACKED_PARTIAL | REJECTED | SUBMIT_UNKNOWN} → … → {FILLED | CANCELED | EXPIRED}`; plus `CANCEL_REQUESTED`, `CANCEL_UNKNOWN`.
- **Write-ahead:** persist intent with `client_order_id` before sending.
- **Ambiguous outcome (timeout/5xx/disconnect):** mark `SUBMIT_UNKNOWN`; block new orders on that market; resolve from the `user_orders` stream and `GET /portfolio/orders?ticker=…&min_ts=…` (there is no `client_order_id` filter — match locally), only after `user_data_timestamp` is later than the submit time; never resubmit until resolved. A duplicate `client_order_id` is rejected only while the original is open, so never reuse IDs.
- Handle post-only rejections, partial fills with fractional counts, IOC remainders, expirations, pause cancellations.
- Prefer cancel/replace only when needed; whether amends lose queue priority is **[VERIFY]** in demo (Stage 6).

### 9.2 Reconciliation
- Fill truth: WS `fill` + REST fills, deduplicated by trade/fill id. Positions computed from fills and compared with `/portfolio/positions`; cash reconciled: start + fills − fees + settlements = balance.
- Account for REST lag using `user_data_timestamp`; a mismatch is declared only after data is fresh past the event.
- Run reconciliation: on startup (before any trading), after every reconnect, after every fill, periodically, and after every settlement.
- Settlement reconciliation: compare Kalshi's result and payout with the locally computed outcome from captured BRTI; any disagreement ⇒ alert and halt pending review.
- Any unresolved mismatch ⇒ halt new orders.

### 9.3 Startup sequence
Load and validate config → verify environment/host/key pairing → check clock offset (NTP) → load state → reconcile with exchange → resolve all `*_UNKNOWN` → subscribe and wait for fresh snapshots and BRTI → enable strategy.

---

## 10. Storage

### 10.1 Raw data (source of truth for research and replay)
- Append-only, compressed newline-delimited JSON files partitioned by date and channel (`data/raw/YYYY-MM-DD/<channel>.jsonl.zst`), each line: raw frame + `recv_wall_ns`, `recv_mono_ns`, `session_id`. Files rotated hourly, checksummed.
- Periodic conversion to Parquet for research (DuckDB queries).
- Raw capture must never block the WS read loop (bounded queue + writer task; on overflow, record a gap event rather than silently dropping).
- Volume: ~15 MB/min uncompressed with the full order book (~21 GB/day); zstd compression is required. Measure the compressed rate in Stage 1 and decide (owner) whether to keep full depth.

### 10.2 PostgreSQL (state, decisions, orders, audit)
All money/price/quantity columns `NUMERIC` (Python `Decimal`); all timestamps `timestamptz` UTC; every row tagged `mode` and `run_id`; CHECK constraints prevent mixing modes in P&L views.

Tables:
- `runs` (run_id, mode, git commit, config hash, model artifact hash, start/end)
- `collection_sessions` and `data_gaps`
- `series_specs` / `settlement_specs` (versioned; rules text + hash; verified_by, verified_at, source URL)
- `fee_schedules` (versioned, effective dates)
- `markets` (ticker, series, open/close UTC, published target, locally computed target, target_validated, status, spec version)
- `market_lifecycle_events`
- `reference_windows` (market, open/close window ticks count, computed averages, Kalshi-published values)
- `decisions` (every candidate incl. NO TRADE: feature snapshot JSONB, model output, executable prices, EV components, risk result + reason codes)
- `orders` (current view) and `order_events` (append-only transitions)
- `fills` (unique exchange fill id)
- `positions_snapshots`, `balance_snapshots`
- `settlements`
- `reconciliation_runs` (inputs, diffs, outcome)
- `risk_events`, `system_events`, `mode_and_kill_events` (audit)
- `model_registry`, `backtest_runs` (params, data range, variant count, results)

Do not store per-tick features or every book delta in Postgres; recompute from raw files. Unique constraints for idempotent ingestion. Nightly `pg_dump` to `data/backups/`.

---

## 11. Testing, monitoring and recovery

### 11.1 Tests (write alongside code; failure paths required)
- **Property tests** (Hypothesis) for price/side/outcome conversion, YES/NO ask derivation, Decimal arithmetic, fee function.
- **Golden tests:** settlement recomputation for real settled markets from captured BRTI must match Kalshi's results (target: 100% where both windows were fully captured; any mismatch investigated).
- Fee model vs actual demo/live fills.
- WS fault injection on recorded fixtures: gaps, duplicates, reorders, disconnect mid-snapshot, stale feed with live heartbeats, malformed frames, unknown fields.
- Schema tests: Pydantic models in strict mode; missing critical field ⇒ fail closed.
- Order state machine: every transition, timeouts, kill -9 during submit followed by restart and reconciliation.
- Determinism: replay twice ⇒ identical decisions; paper-session vs replay of the same recorded data ⇒ identical decisions.
- Mode safety: tests proving paper/demo processes cannot construct a LiveVenue or load live keys; live host + demo key (and vice versa) rejected.
- Contract tests against the demo API (run manually/scheduled, not in unit CI).

### 11.2 Monitoring and alerting (local)
Structured JSON logs with rotation; secrets redacted. Health metrics: feed freshness per channel, seq gaps, reconnects, clock offset, queue depth, decision latency, order latency, reject rate, reconciliation status. Alerts via desktop notification plus one optional push channel (e.g. ntfy/Telegram webhook — owner's choice). Alert on: connection loss, staleness, gaps, risk breaches, rejects, reconciliation mismatch, settlement disagreement, unexpected exit, sleep/wake.

### 11.3 Runbooks (`docs/RUNBOOKS.md`)
Reconciliation mismatch; stuck/unknown order; exchange pause or outage; feed outage; laptop wake with open positions; key compromise/rotation; how to flatten manually on the Kalshi website.

---

## 12. Stages and acceptance gates

**Stage 0 — Verification spike (no app code; small scripts allowed).**
Confirm every item in §3 from official docs; get demo credentials; make one authenticated read call each to demo and production public data; subscribe to `cfbenchmarks_value` and `orderbook_delta` for a live KXBTC15M market; measure round-trip latency from this machine. Output `docs/VERIFIED_FACTS.md`, `docs/SETTLEMENT_SPEC.md`, `docs/DECISIONS.md`.
*Accept:* owner reviews the docs; all [VERIFY] items resolved or explicitly marked as risks.

**Stage 1 — Minimal foundation + recorder (start recording ASAP).**
Repo, `pyproject.toml`, config (Pydantic settings, per-environment hosts), logging, `.env.example`, Docker Compose Postgres, Alembic baseline, the `recorder` process writing raw files, sleep/wake + gap detection, README.
*Accept:* recorder runs for 48 h (while awake) with gaps recorded; README reproduces setup on a clean machine.

**Stage 2 — Normalization, state and settlement validator.**
Book builder with seq handling, BRTI window accumulator, market lifecycle and rollover, target validation, data-quality flags, settlement recomputation vs Kalshi results, Postgres tables for markets/specs/windows.
*Accept:* golden settlement tests pass on all fully captured markets; injected faults are flagged and would block trading. Concretely (D-023): `kbot validate-settlements --cf` PASS over the 48-hour run, and `kbot validate-books` with 0 unexplained gaps and ≥ 99% within-1-s agreement with Kalshi's ticker.

**Stage 3 — Replay, Model 0, execution simulator, research. GO/NO-GO.**
Deterministic replay engine, Model 0, calibration, market-mid benchmark, fill simulator with latency and maker bounds, fee model, research reports, locked holdout.
*Accept:* reproducible report per §7; owner makes the go/no-go decision (§7.5). **No-go ends the build here.**

**Stage 4 — Strategy, risk, order state machine (SimVenue), minimal dashboard.**
*Accept:* strategy cannot bypass risk (tests); every rejection path tested; kill switch works from CLI with API stopped.

**Stage 5 — Paper trading on live data.**
Run until the pre-registered sample size is reached (not a fixed calendar period). Fault drills: kill -9, network drop, sleep/wake, Thursday maintenance.
*Accept:* paper decisions equal replay decisions on the same data; paper results consistent with Stage 3 expectations; all drills pass.

**Stage 6 — Demo exchange integration.**
Real API, demo money: order placement, partial fills, cancels, expirations, order groups, cancel-all, duplicate `client_order_id` behavior, reconnect + reconciliation, fee calculation vs actual fills, queue position endpoint.
*Accept:* zero unexplained reconciliation differences over a defined number of orders; idempotency behavior documented.

**Stage 7 — Controlled live pilot (owner authorization required).**
Dedicated subaccount, minimal size, strict limits, exchange-side backstops on every order, daily live session expiry, daily review of decision journal.
*Accept:* owner explicitly authorizes; predefined stop criteria (max loss, max mismatches, EV realization ratio) written before start.

**Stage 8 — Cloud migration plan (document only).**
Compute, managed/backed-up Postgres, secrets manager + least-privilege IAM, storage/backups, monitoring/alerting, networking, deploy/rollback, cost, region latency to Kalshi. Separate project phase.

---

## 13. Technology (deliberately small)

- Python 3.12+, `asyncio`, `httpx`, `websockets`, `pydantic` v2 + `pydantic-settings`, `cryptography` (request signing), SQLAlchemy 2.x + Alembic, `psycopg`.
- `zstandard`, `pyarrow`, DuckDB, NumPy, Pandas or Polars, SciPy, scikit-learn (calibration).
- FastAPI + one static HTML page for the dashboard (React/Next.js optional after Stage 5).
- `pytest`, `hypothesis`, Ruff, mypy or Pyright, `pre-commit`.
- Docker Compose for Postgres only.
- Not used initially: Redis, Kafka, Kubernetes, microservices, cloud SDKs, XGBoost, third-party Kalshi SDKs in the trading path.

## 14. Repository layout

```text
kalshi-btc15m/
├── src/kbot/
│   ├── config.py            # pydantic-settings; per-env hosts; mode
│   ├── clock.py
│   ├── units.py             # Decimal prices/qty, YES/NO conversions (single source)
│   ├── kalshi/              # auth/signing, rest client, ws client, rate limiter, schemas
│   ├── recorder/            # raw capture process
│   ├── ingest/              # normalizer, validators, book builder, brti window
│   ├── market/              # lifecycle, rollover, settlement_spec, target validation
│   ├── features/
│   ├── models/              # model0, calibration, registry
│   ├── strategy/
│   ├── risk/
│   ├── execution/           # gate, venues (sim/demo/live), order state machine, reconciler
│   ├── engine.py            # event loop wiring
│   ├── storage/             # raw file writer, db models, repositories
│   ├── api/                 # FastAPI read-only + kill switch
│   └── cli.py               # run recorder/engine/replay, kill, reconcile, status
├── research/                # backtests, reports, notebooks (import from src only)
├── migrations/
├── tests/{unit,property,integration,replay,fixtures}
├── docs/                    # VERIFIED_FACTS, SETTLEMENT_SPEC, DECISIONS, RESEARCH_LOG, HOLDOUT, RUNBOOKS
├── data/ logs/              # gitignored
├── docker-compose.yml  pyproject.toml  .env.example  .gitignore  README.md
```

## 15. Security
Secrets only in `.env`/key files outside the repo, file permissions restricted; private keys never logged, printed, committed, or placed in fixtures/notebooks; separate demo and live keys; key rotation documented; `pre-commit` secret scan.

## 16. First deliverable
Stage 0 outputs plus a short implementation plan for Stages 1–2. Not a trading bot.
