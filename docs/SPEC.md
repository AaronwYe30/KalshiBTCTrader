# Kalshi BTC 15-Minute Trading Bot — Project Specification v2 (Local-First)

> **Audience:** Claude Code (implementer) and the project owner.
> **Status:** Supersedes the v1 handoff. Research-first. No live trading without explicit owner authorization.
> **Version:** v2.7.18 — 2026-12-04 (history in the Changelog at the end). Detailed evidence for every fact in §3 is in `docs/VERIFIED_FACTS.md` (source URLs, dates, script output). Re-verify anything marked **[VERIFY]** before relying on it.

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
9. **Keep this spec current, continuously.** Update this file in the same piece of work whenever any of these happens — do not batch updates to the end of a stage: a decision is added to `DECISIONS.md`; a rule, threshold or design choice changes; a stage's status changes (started, built, accepted, blocked); a research or holdout result comes in; a command is added. Update the stage status table (§0.1), the affected section, that stage's notes in §12, Appendix A/B as needed, and add a changelog line. Then sync the Project copy (`claude/kalshi_btc15m_bot_spec_v2.md`). `docs/DECISIONS.md` stays the detailed log (reasoning, evidence, dates); this spec carries the rules that are in force. If the two disagree, stop and ask the owner.

### 0.1 Stage status (update whenever a stage's status changes)

| Stage | Status | Date | Key decisions |
|---|---|---|---|
| 0 — Verification spike | **Accepted by the owner** | 2026-11-28 | D-001…D-016 |
| 1 — Foundation + recorder | **Accepted by the owner** (56 h clean run; README-on-clean-machine check still open) | 2026-12-01 | D-017…D-019, D-035 |
| 2 — Normalization, state, settlement validator | **Accepted by the owner** (226/226 settlements; books 99.99%) | 2026-12-01 | D-020…D-023, D-036 |
| 3 — Research / go-no-go | In progress. **Holdout P (2026-12-01): H-001 FAIL, H-002 FAIL** — strategy family 1 has no edge. Exploratory work since (market calibration D-033, spreads, liquidity rewards, deep analysis with D-032 and D-037 answered, direction model, overnight batch; details §7.7): **no edge found**; Kalshi's hourly BTC ladders and weather markets (2026-12-03) likewise give a taker nothing — one maker-side lead (selling hourly range long shots) is being checked on trade prints (§7.8). **H-005 registered 2026-12-02 (D-038):** bet only when the direction model says a side is underpriced by ≥ 5¢ after fee; one-time test on Holdout E from 2027-02-01. Both recorders are stopped (Coinbase 2026-12-02, D-040; Kalshi 2026-12-03, D-043); the Kalshi recorder is restarted before 2027-01-01 only if a backfill check (D-041/D-042) passes, because H-005 needs January's order books. **Owner go/no-go deferred to the H-005 result.** | — | D-024…D-034, D-037…D-043 |
| 4–8 | Not started | — | — |

---

## 1. Objective and the go/no-go principle

Determine whether a **repeatable, executable, risk-adjusted edge** exists in Kalshi BTC 15-minute markets **after fees, spread, slippage, latency, partial fills, adverse selection and operational risk**, and only then trade it at small size.

The default expectation is **no edge**. These markets have a near-closed-form fair value (§5) and are quoted by professional market makers with low-latency infrastructure. A Python process on a home connection is at a structural latency disadvantage. The project is therefore built so that **the research stage can end the project cheaply** (go/no-go gate, Stage 3) before execution, risk and live infrastructure are built.

Optimize long-run net P&L subject to drawdown and risk-of-ruin limits. Win rate and trade count are diagnostics only.

---

## 2. Local-first delivery

- Everything runs on one ordinary computer: Python backend, local PostgreSQL (**Postgres.app on macOS, localhost:5432, user/db `kbot`** — D-017; Docker is not used), local files for raw data/Parquet/logs/backups, `.env` for secrets (gitignored).
- No AWS, cloud database, hosted broker, Kubernetes or paid service is required for any stage before Stage 8.
- The Python app must be runnable and debuggable directly from a terminal/IDE.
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
   **Recorder rules in force (Stage 1–2 findings):**
   - The BRTI reference feed runs on its own connection, separate from the market connection.
   - **One subscription id (sid) per channel per connection** (D-018). A repeat `subscribe` for a channel just replies `ok`. Add markets with `update_subscription` and remove them with `update_subscription` + `delete_markets`; **never** `unsubscribe` a shared sid per market (that silenced an active market for 13 minutes in trial 1). Use `get_snapshot` to resync a book.
   - `ok` / `unsubscribed` control replies consume sid sequence numbers; the gap checker must count them.
   - Set `use_yes_price=false` explicitly so NO levels arrive in NO-leg pricing (D-007).
   - Silence watchdog: a subscribed, open market with no frames for 60 s raises `market_silent` and triggers recovery.
   - **One zstd compressor per raw file** (D-019); a shared compressor corrupted files. Read raw files with the streaming reader only, never whole-file decompression.
   - Book validity (D-021): a book is invalid (blocks trading) on a seq gap, a crossed book, or before its first snapshot after (re)subscribe; it becomes valid again only after a fresh snapshot.
   **Spot price recorder (D-031):** `kbot record-spot` is a **separate process** that records Coinbase Exchange BTC-USD `ticker` and `heartbeat` (public feed, no key; VERIFIED_FACTS §10) with local receive timestamps, in the same raw format, under `data/spot/` (own manifest and meta log; no Kalshi tool reads it). It is separate so a spot-feed problem can never affect Kalshi capture. A connection with no message for 10 s (heartbeats arrive every second) is treated as dead and reconnected; disconnects are logged; out-of-order tickers are counted; any internal failure stops the process loudly. Ran 2026-12-01 13:18 → 2026-12-03 00:52 UTC; **stopped by the owner (D-040)**, data kept in `data/spot/`; it may be restarted later as a new session. Spot is a feature only, never a label.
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
Until Stage 5 recording provides enough live order-book history, the market benchmark is the **last trade price before each checkpoint** (from `/markets/trades` / `/historical/trades`), because recorded mid is not available for the research period.

### 7.6 Holdout rules in force (D-025, D-028, D-030)
- **Two-part locked holdout** (`docs/HOLDOUT.md`, locked — never edit):
  - **Holdout P (past):** markets closing 2026-11-01 → 2026-11-28 UTC.
  - **Holdout E (forward):** markets closing in January 2027.
  - **Research period:** 2026-09-23 → 2026-10-31, plus 2026-11-29 onward (before Holdout E).
- Research code goes through the holdout guard (`src/kbot/research/holdout.py`), which refuses holdout dates. Only the holdout evaluation is allowed past it.
- Every hypothesis is pre-registered in `docs/RESEARCH_LOG.md` (features, parameters, selection rule, pass level) and its model is **frozen to a file** before any holdout data is loaded.
- The holdout is evaluated **once** with `kbot holdout-evaluate --i-understand-this-runs-once`, which refuses to run unless: the flag is given; `DECISIONS.md` records "Stage 1 accepted by the owner" and "Stage 2 accepted by the owner"; and no lock file `data/derived/holdout/P.lock` exists. The lock is written after the data download and before scoring, so a second run is impossible. Results are written automatically to `RESEARCH_LOG.md` and `data/derived/holdout/P_result.json`.
- Every variant tried is counted and reported.
- **Holdout P opened for exploration (D-039, 2026-12-02):** after its one-time evaluation, exploratory scripts may use closes Nov 1–28 as a third sample. `docs/HOLDOUT.md`, the P lock, the `kbot` commands, the guard in `holdout.py` and all Holdout E rules are unchanged; findings still need a pre-registered Holdout E test.
- **Holdout E — H-005 (D-038):** evaluated once with `kbot h005-evaluate --i-understand-this-runs-once` (`src/kbot/research/h005.py`). It refuses before 2027-02-01 02:00 UTC, without the flag, if H-005 is not in RESEARCH_LOG, if the frozen model's sha256 differs, or if `data/derived/h005/E.lock` exists; a file-name-only preflight runs before the lock, and the lock is written before any January data is read. Results go to RESEARCH_LOG and `data/derived/h005/E_result.json`. `kbot h005-research-check` runs the identical code on research period E only. Exploratory scripts refuse data from 2027-01-01.

### 7.7 Research results to date
- **Labels:** 6,410 / 6,410 settled markets (2026-09-22 → 11-29) reproduced exactly from CF BRTI history, 0 ties; 80 missing 15-minute slots (likely maintenance).
- **H-001 (Model 0 vs market):** 15-minute volatility window selected. Model 0 is **worse than the last trade price** at every checkpoint, significantly at 300, 120 and 60 s before close. It is unbiased but overconfident (e.g. ≥ 90% calls at 600 s stated 95.2%, won 92.5%). Holdout pass level: 99%.
- **H-002 (calibrated Model 0):** candidates Student-t, empirical z, Platt scaling; fit 2026-09-23 → 10-20, selected on 10-21 → 10-31. Platt selected among the three on validation log loss (0.27705 vs 0.27712 empirical z, 0.27862 Student-t); uncalibrated Model 0 scored 0.27664 on the same days, so calibration did not improve on it. It still loses to the market at 120 and 60 s. Frozen model: `data/derived/h002/frozen_20261129T171313Z.json`. Holdout pass level: 99.5%.
- **Holdout P result (evaluated once, 2026-12-01; 2,656 markets closing 2026-11-01 → 11-28, 28 days; `data/derived/holdout/P_result.json`, locked):** `diff` = market log loss − model log loss (positive = model better), day-block bootstrap CI.
  | Checkpoint | H-001 diff [99% CI] | H-002 diff [99.5% CI] |
  |---|---|---|
  | 600 s | −0.00012 [−0.00476, 0.00459] | +0.00237 [−0.00201, 0.00692] |
  | 300 s | −0.00746 [−0.01437, −0.00086] | −0.00558 [−0.01162, 0.00080] |
  | 120 s | −0.01460 [−0.02671, −0.00450] | −0.01399 [−0.02580, −0.00403] |
  | 60 s | −0.00016 [−0.00456, 0.00451] | −0.00226 [−0.00709, 0.00286] |
  | 30 s | −0.00175 [−0.00530, 0.00183] | −0.00235 [−0.00654, 0.00243] |
  **H-001 FAIL, H-002 FAIL.** No checkpoint has a CI above 0. The model is significantly *worse* than the last trade price at 120 s (both) and 300 s (H-001), and indistinguishable elsewhere. This confirms the research-period finding out of sample.
- **Exploratory studies** (details, numbers and file paths in `docs/research/EXPLORATORY_RESULTS.md`; every look counted):
  - *Market calibration (D-033, 2026-12-01):* no robust mispricing; near-certain contracts priced about right at ≤ 2 min left.
  - *Spreads (2026-12-01):* minimum tick almost always; a taker needs > ≈ 2.25¢ of edge near 50¢. *Liquidity rewards:* none on KXBTC15M.
  - *Deep analysis (2026-12-02):* Kalshi moves before our BRTI and Coinbase feeds (D-032, no speed gap); makers earn ≈ 0 (D-037); flow, favourites, open minute: nothing.
  - *Direction model:* as accurate as Kalshi's price at every point (75% from ~7 min left), never profitable at the real ask.
  - *Selective disagreement scan → H-005 (D-038):* +7.9¢ on 125 recorded bets vs −1.5¢ on 1,655 Sep–Oct bets; November with the frozen model −0.6¢ (943 bets, last trades).
  - *First-90-second trend:* nothing significant; ≥ $50 moves held 73.3% (Sep–Oct), 70.2% (Nov), 63.7% (recordings).
  - *Overnight batch:* resting-order H-005, breakdowns, time of day, big trades, opening seconds: no new edge.
  - *KalshiBot audit:* its paper profits came from Kalshi quotes ~13 s stale; its rule loses on Sep–Oct.
  - *Settlement minus target:* nothing known at the open beats the price; the Saturday/Friday lean did not repeat in November.
  - *Odd balls:* the Dec 1 5:30–5:45 pm ET crash ($537.67 below target) explained; no bounce pattern after big moves.
  - *Coinbase taker flow (buy/sell imbalance, CVD):* explains the current minute's move, predicts nothing over the next 5 or 15 min, adds nothing to Kalshi's price.
  - *Cross-market consistency (2026-12-02/03; `consistency_scan.py`):* the same BTC outcome sold in several series (e.g. "below $55k in December" vs "in 2026") checked on live order books after fees: three snapshots (≈ 23,000–30,000 checks each) found 2–3 broken rules each time, profitable by +0.4–0.6¢ × 26–54 sets (≈ $0.16–0.26), lasting minutes to hours. **Real gaps, worth cents; not pursued.**
  - *"Floor" trades (another trader's claim, owner's question):* targets above $59,400 went UP 48.5% of the time (6,167 windows), not always; targets within $100 of the month's lowest price so far went UP 62% (60 windows, ±13 points, not significant, not checked against prices); the quoted Nov 24 2:15–2:30 am ET window settled DOWN by $6.99.
  - *Near-certain favourites at real prices (`btc_candles.py`):* the ≥ 90¢ side first seen with 5–10 min left is fairly priced; exactly at 10 min left +1.8¢ / +1.9¢ (Sep–Oct / November, ≈ 1 SE each); see the re-run below and the backfill test (§7.8).
  - *Algorithm bake-off (owner's list; `scripts/research/algos_2026-12-02/`, report `docs/research/algos_2026-12-02/report.txt`):* Kalman and particle filters (with MultiPath-style paths), conformal, isotonic, logistic, boosted trees, a neural net and CEM-tuned rules, fit Sep–Oct and tested on November: **every method was less accurate than Kalshi's price** (≥ 3 SE), none helped in a blend, betting ≈ 0. Control, RL and planning methods do not apply to a price-taker.
  - *Other coins' 15-minute markets (`kalshi_scan.py sister`; ETH, SOL, XRP, DOGE, HYPE, BNB; October, 1,000 markets each, real 1-minute bid/ask; `docs/research/sister_2026-12-03/sister_report.txt`):* priced about as fairly as BTC (spread 1¢ at 10 and 5 min left). Favourites 0.90–0.98 at 10 min left, pooled: +0.6¢ (SE 0.8; 6 of 12 coin-sides positive); at 5/2/1 min −0.8¢ to −0.3¢. Long shots 0.02–0.10 lose the taker 0.1–1.4¢, about the fee. Of 287 cells, 4 are beyond +2.58 (≈ 1.4 expected; one is an all-win cell) and 12 beyond −2.58 (taker costs). **No softer market among them, and the favourite effect does not generalize.**
  - *Hourly BTC ladders (`ladder_scan.py`; every KXBTCD "above $X" and KXBTC range event closing Sep 27 → Nov 28, ≈ 1,480 hours each; real 1-minute bid/ask 60/30/15/5 min before close; report `docs/research/ladder_2026-12-03/ladder_report.txt`):* KXBTCD is fair (the 90–100¢ side −1.2¢ to +1.0¢; 1¢ contracts lose ≈ 1¢ at the price floor; 10–50¢ buyers lose about spread + fee). **KXBTC 5–10¢ YES asks are far too high** (−5.1¢ to −7.7¢ per contract in both periods), but the NO side also loses (wide spread): **no taker edge; only a maker could collect it** — checked next (§7.8). Consistent with published Kalshi research (Bürgi, Deng & Whelan).
  - *Weather daily highs (`kalshi_scan.py weather`; 7 cities × 46 days; bracket rules reproduce Kalshi 1,878/1,878; report `docs/research/weather_2026-12-03/weather_report.txt`):* a day-old public forecast vs the market at 9 am ET: log loss 0.409 vs 0.276; 418 bets −0.4¢ (SE 1.7). **No edge from public forecasts.**
  - *All 15-minute rules re-run on one data set (owner's request; `scripts/research/rerun_2026-12-03/rerun_all.py`, report `docs/research/rerun_2026-12-03/rerun_report.txt`):* 29 rules on 6,804 windows closing Sep 23 → Dec 3 (Sep–Oct, November, recordings; Holdout E untouched), whole-minute bid/ask, buy at the ask, 10-lot fee, models out of sample. 5 rules made money overall, 3 in all three periods; **only one beyond noise: the ≥ 90¢ favourite at exactly 10 min left, +1.83¢/contract over 654 bets (t 2.24; +1.80 / +1.92 / +1.61¢ by period).** Found by looking at Sep–Oct and one of 29 rules, so suggestive, not proof (≈ 800 new bets would confirm 1.8¢ at 2 SE). H-005 and KalshiBot's H-MAIN are positive on the recordings but negative on Sep–Oct. **Not registered;** owner's choice.
- **Conclusion:** by the rule in §5.2 (a model that does not beat the market out of sample has no edge), **strategy family 1 — Model 0 vs taker prices — is ruled out.** H-001 and H-002 are closed and are not re-tested on Holdout E. The execution-level questions (speed gap D-032, market making D-037, market calibration D-033) have since been answered with no edge; H-005 is the only open test. Kalshi's hourly BTC ladders, monthly/yearly BTC markets and weather markets were checked the same way (2026-12-02/03): no taker edge anywhere; the one lead left is maker-side (§7.8).

### 7.8 Next research (adopted 2026-11-30; descriptive, research data only)
- **Kalshi-vs-BRTI lead–lag (D-032) and market making (D-037; strategy family 3):** done 2026-12-02 on the December recordings (§7.7, deep analysis): Kalshi leads our feeds and makers earn ≈ 0, so H-003 and H-004 were not registered. Any new hypothesis is still pre-registered and evaluated once on Holdout E.
- **Market calibration (D-033):** built as `kbot market-calibration` (14 price buckets × 5 checkpoints, research P only, 99% day-block CI, taker fee at the mean price, count expected by chance printed); run 2026-12-01: no robust mispricing (§7.7). The last trade is not an executable price, so "after fee" is an upper bound.
- **Range long-shot maker check (adopted 2026-12-03; exploratory; trades on markets closing Sep 27 → Nov 28 only):** `scripts/research/range_maker_2026-12-03/range_maker.py` reads Kalshi trade prints (the taker's side is printed) on KXBTC range contracts that were 2–20¢ at 30 or 15 min before close, and computes what the makers earned, held to settlement, with and without the 0.0175 maker fee, Sep–Oct vs November, plus how many contracts and dollars per day all makers shared. **Decision rule, set before the run:** a paper maker bot is built only if makers who SOLD the 2–10¢ long shots made ≥ +2.0¢ per contract after the maker fee with t ≥ 2.58 in both periods and all makers together earned ≥ $100/day in both; otherwise this lead is closed. A pass is still an upper bound (a new order waits at the back of the queue and tends to be filled when the price is moving against it) and would need a paper test on recorded order books before any money.
- **Backfill test (D-041; rule and bar fixed 2026-12-03 before any of the data was downloaded):** `scripts/research/backfill_2026-12-03/backfill.py` downloads every KXBTC15M market from the series launch (first settled market 2025-12-10; 26,685 markets to 2026-09-22) with its 1-minute bid/ask, from Kalshi's public API (no rule has been looked at on these months). **One test, run once with `rerun_all.py`:** buy the side priced 90–99.9¢ with exactly 10 min left (candle ending then, spread ≤ 5¢, 10-lot taker fee, hold to settlement); **PASS = P&L > 0 per contract and day-clustered t ≥ 2.58.** **Also fixed before any backfill data was analysed (D-042, 2026-12-03 23:45 ET):** H-005's rule at whole minutes (frozen model, θ 5¢, 1:00–14:00) on the backfill; PASS = ≥ 500 bets and 99% day-block CI above 0 (H-005's own bar). It does not replace the January test; it decides whether the recorder is still needed. Everything else on the backfill is exploratory. A PASS leads to a forward paper test, not money.
- **Archive check (fixed 2026-12-04 before any archived candle for the recorded days was downloaded):** the backfill verdicts rest on Kalshi's archived 1-minute candles, so they count only if those candles match our own recording. `backfill.py --recorded` downloads the candles for markets closing 2026-11-29 → 2026-12-04 05:00 UTC (since 2026-12-04 the downloader signs its GETs with the read-only key like cf-download, asks the archived address first, slows itself down after 429s, and never saves a give-up as "no prices"; the same save rule was added to range_maker.py); `scripts/research/candle_check_2026-12-04/candle_check.py` (analysis VM, `~/work/ext` from ext.py) compares every whole-minute candle bid/ask with the recorded quote at lags 0, ±1 s, ±60 s. **USABLE = best lag 0 or ±1 s, ≥ 90% of minutes equal to the cent on bid and ask at that lag, mean ask gap < 1¢; otherwise the D-041/D-042 verdicts are not trusted.** It also reprices FAV90 at 10 min left on the recorded days from both sources and reports depth and the price 1 s / 5 s later. Already known from the recording alone (exploratory, 44 bets, Nov 29 → Dec 4): +1.61¢/contract after fee, median 2,197 contracts offered at the bet price (≥ 100 in 95% of bets), price 5 s later on average 0.26¢ worse — a slow order gives up about a sixth of the margin.
- **Not pursued now (D-034):** YES + NO ask < $1 (needs a crossed book, which the exchange prevents); Polymarket feed (deferred); H-002 stays registered.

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
- Volume: measured in Stage 1 at ≈ 2.4 GB/day compressed with full order-book depth (~40 GB/day uncompressed). Full depth is kept.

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

**Built so far:** migration 0001 (`runs`, `collection_sessions`, `data_gaps`) and 0002 (`settlement_specs`, `markets`, `settlement_checks`). The other tables are added in the stage that first needs them.

Do not store per-tick features or every book delta in Postgres; recompute from raw files. Unique constraints for idempotent ingestion. Nightly `pg_dump` to `data/backups/` (`kbot db-backup`).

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
*Outcome:* **accepted 2026-11-28** (D-016). Rules that came out of it: production key is **read-only** by design (D-005); `use_yes_price` set explicitly (D-007); order-construction code blocked until the NO-order price scale is verified in demo (D-008); settlement window, rounding and target rule verified (D-011…D-015, SETTLEMENT_SPEC v0.2); CF history passthrough gives ≥ 1,024 days of BRTI.

**Stage 1 — Minimal foundation + recorder (start recording ASAP).**
Repo, `pyproject.toml`, config (Pydantic settings, per-environment hosts), logging, `.env.example`, Postgres (Postgres.app), Alembic baseline, the `recorder` process writing raw files, sleep/wake + gap detection, README.
*Accept:* recorder runs for 48 h (while awake) with gaps recorded; README reproduces setup on a clean machine.
*Outcome:* **accepted 2026-12-01** (D-035). 56.1 h session with 0 sequence gaps, 0 dropped, 0 sleep events, 0 silent markets; one logged ~1 s reconnect per connection outside any closing window. Rules: Postgres.app instead of Docker (D-017); one sid per channel (D-018); one compressor per file (D-019); recorder rules in §4.2. Measured volume ≈ 2.4 GB/day compressed (≈ 150 GB through January 2027). Lesson: research downloads share the read rate limit with the recorder's market polling — run them at a gentler rate (e.g. `--rate 30`). **Open:** README-on-a-clean-machine check not yet done; revisit before Stage 8.

**Stage 2 — Normalization, state and settlement validator.**
Book builder with seq handling, BRTI window accumulator, market lifecycle and rollover, target validation, data-quality flags, settlement recomputation vs Kalshi results, Postgres tables for markets/specs/windows.
*Accept:* golden settlement tests pass on all fully captured markets; injected faults are flagged and would block trading. Concretely (D-023): `kbot validate-settlements --cf` PASS over the 48-hour run, and `kbot validate-books` with 0 unexplained gaps and ≥ 99% within-1-s agreement with Kalshi's ticker. **Thresholds confirmed by the owner 2026-11-29.**
*Outcome:* **accepted 2026-12-01** (D-036). `validate-settlements --cf --db` PASS: 226/226 markets match Kalshi, 0 broken target chains, 1 rules variant, 0 BRTI conflicts. `validate-books`: 224 fully recorded markets, lowest within-1-s agreement 99.67%, pooled 99.99% over 206,150 checks; the 27 mismatches are all the empty-side display case; 0 crossed, 0 off-grid. Book comparison at exchange time (`ts_ms`); book validity rules D-021; test fixtures committed (D-022).

**Stage 3 — Replay, Model 0, execution simulator, research. GO/NO-GO.**
Deterministic replay engine, Model 0, calibration, market-mid benchmark, fill simulator with latency and maker bounds, fee model, research reports, locked holdout.
*Accept:* reproducible report per §7; owner makes the go/no-go decision (§7.5). **No-go ends the build here.**
*Status:* groundwork built before Stage 2 acceptance (D-024, D-027); progress and results in §0.1 and §7.7; holdout rules §7.6 (D-026, D-029, D-030, D-038). Go/no-go (§7.5) deferred to H-005's one-time Holdout E result in February 2027. Not yet built: execution simulator with latency/maker bounds (§7.3), fee model, replay of recorded books into decisions. Model inputs use only data stamped strictly before each checkpoint (no look-ahead).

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
- Postgres.app (macOS) for Postgres. `docker-compose.yml` is kept only as an unused alternative (D-017).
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
│   ├── research/            # labels, holdout guard, trades, h001, h002, holdout_eval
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
├── pyproject.toml  .env.example  .gitignore  README.md  CLAUDE.md
```

## 15. Security
Secrets only in `.env`/key files outside the repo, file permissions restricted; private keys never logged, printed, committed, or placed in fixtures/notebooks; separate demo and live keys; key rotation documented; `pre-commit` secret scan.

## 16. First deliverable
Stage 0 outputs plus a short implementation plan for Stages 1–2. Not a trading bot.

---

## Appendix A — `kbot` commands (as built)

| Command | Stage | Purpose |
|---|---|---|
| `kbot config` / `kbot status` | 1 | Show config (no secrets) / recorder health and coverage |
| `kbot record` | 1 | Run the recorder |
| `kbot cf-depth` | 0 | Check how far back CF BRTI history goes |
| `kbot db-import-meta` | 1 | Load recorder sessions and gaps into Postgres |
| `kbot db-backup` | 1 | `pg_dump` to `data/backups/` |
| `kbot validate-settlements [--cf] [--db]` | 2 | Recompute settlements vs Kalshi results |
| `kbot validate-books [--hours N]` | 2 | Rebuild books, check gaps and agreement with ticker |
| `kbot markets-download` / `kbot cf-download` | 3 | Download settled markets / CF BRTI history (cached) |
| `kbot build-labels` | 3 | Build settlement labels from CF history |
| `kbot trades-download [--rate]` | 3 | Last trade before each checkpoint (research period only) |
| `kbot h001-research` / `kbot h002-research` | 3 | Run H-001 / H-002 on research data; H-002 writes the frozen model |
| `kbot holdout-evaluate --i-understand-this-runs-once` | 3 | One-time holdout evaluation (locked, §7.6) |
| `kbot record-spot [--minutes N]` | 3 | Separate Coinbase BTC-USD spot recorder → `data/spot/` (D-031) |
| `kbot market-calibration [--level --resamples]` | 3 | D-033: market price vs outcome by bucket and checkpoint, research period only |
| `kbot h005-research-check --start D --end D [--procs N]` | 3 | H-005 rule on research period E only (monitoring; refuses January) |
| `kbot h005-evaluate --i-understand-this-runs-once` | 3 | ONE-TIME H-005 test on Holdout E, from 2027-02-01 02:00 UTC (locked, §7.6) |

## Appendix B — Decision index by stage

Full text, reasoning and evidence are in `docs/DECISIONS.md`.

| Stage | Decisions | Summary |
|---|---|---|
| 0 | D-001 … D-016 | Verified API, settlement and data facts; read-only prod key (D-005); `use_yes_price` explicit (D-007); order code blocked until demo verification (D-008); settlement and recorder design (D-011…D-015); Stage 0 accepted (D-016) |
| 1 | D-017 … D-019, D-035 | Postgres.app; one sid per channel; one compressor per file; Stage 1 accepted (D-035) |
| 2 | D-020 … D-023, D-036 | Stage 2 overlaps the 48-hour run; book validity rules; fixtures committed; acceptance thresholds (confirmed 2026-11-29); Stage 2 accepted (D-036) |
| 3 | D-024 … D-034, D-037 … D-043 | Stage 3 groundwork; two-part holdout; H-001; build before acceptance, holdout after; holdout boundary; H-002; locked holdout command; spot recorder (D-031); lag study (D-032); market calibration (D-033); items not adopted (D-034); market-making study (D-037); H-005 registered, go/no-go deferred to it (D-038); Holdout P opened for exploration (D-039); Coinbase spot recorder stopped (D-040); backfill test of the 10-minute favourite rule (D-041); H-005 also checked on the backfill (D-042); Kalshi recorder stopped (D-043) |

## Changelog
- **v2.7.18 (2026-12-04):** backfill downloader fixed (429 give-ups were being saved as "no prices"; signed requests, self-throttling, archived address first); archive check added before the backfill verdicts are read (`backfill.py --recorded`, `candle_check.py`; rule fixed in advance); depth and 5-second slippage of FAV90@10 on the recordings; §7.8.
- **v2.7.17 (2026-12-03):** Kalshi recorder stopped by the owner (D-043); restart before 2027-01-01 only if a backfill check passes; §0.1, Appendix B.
- **v2.7.16 (2026-12-03):** H-005 (whole-minute version) also checked once on the backfill (D-042), to decide whether the recorder is still needed; §7.8.
- **v2.7.15 (2026-12-03):** backfill from the series launch (2025-12-10; 26,685 markets) planned; the 10-minute favourite rule's one-time test on it fixed before download (D-041); §0.1, §7.7, §7.8, Appendix B.
- **v2.7.14 (2026-12-03):** every 15-minute rule re-run on one data set (Sep 23 → Dec 3): one rule (≥ 90¢ favourite at 10 min left, +1.8¢, t 2.2) positive in all periods; not registered; §7.7.
- **v2.7.13 (2026-12-03):** hourly BTC ladders (KXBTCD, KXBTC) and weather markets scanned — no taker edge; 5–10¢ range long shots are overpriced by 5–7¢ at the ask, a maker-only lead, to be checked on trade prints under a rule set in advance; consistency re-runs: gaps worth cents; §0.1, §7.7, §7.8.
- **v2.7.12 (2026-12-03):** other coins' 15-minute markets scanned — priced as fairly as BTC; the favourite effect does not generalize; §7.7.
- **v2.7.11 (2026-12-02):** near-certain favourites at real prices — not worth a test; first live consistency snapshot; algorithm bake-off — no method beats or adds to Kalshi's price; §7.7.
- **v2.7.10 (2026-12-02):** Coinbase spot recorder stopped by the owner (D-040); only the Kalshi recorder runs until 2027-02-01; §0.1, §4.2, Appendix B.
- **v2.7.9 (2026-12-02):** "floor" trade claims checked — not supported; §7.7.
- **v2.7.8 (2026-12-02):** cross-market consistency idea and read-only scanner (`consistency_scan.py`); §7.7.
- **v2.7.7 (2026-12-02):** Coinbase taker-flow test — no predictive value at 5 or 15 min; §7.7.
- **v2.7.6 (2026-12-02):** Holdout P opened for exploratory research (D-039); November checks — near-certain favourites at 10 min left repeat, everything else does not; §7.7 study details moved to `docs/research/EXPLORATORY_RESULTS.md`; §0.1, §7.6, §7.7, Appendix B.
- **v2.7.5 (2026-12-02):** odd balls — Dec 1 5:45 pm crash explained; near-certain favourites at ~10 min left to confirm with `btc_candles.py`; older §7.7 bullets condensed; §7.7.
- **v2.7.4 (2026-12-02):** settlement minus target per window — no pattern known at the open beats the price; Saturday/Friday lean to watch; §7.7. §7.8 calibration item shortened (done).
- **v2.7.3 (2026-12-02):** KalshiBot audit — its paper profits came from quotes ~13 s stale; its rule loses on Sep–Oct; §7.7. Stage 3 notes in §12 shortened; §7.8 and the §7.7 conclusion updated (D-032/D-037 answered).
- **v2.7.2 (2026-12-02):** overnight exploratory batch — no new edge; first-90 s fade after big moves to be re-checked on December; market-scan scripts ready; §7.7.
- **v2.7.1 (2026-12-02):** added the first-90-second trend study (separate chat) to §7.7; numpy added to `pyproject.toml` (used by `h005.py`, listed in §13).
- **v2.7 (2026-12-02):** H-005 registered (D-038) with `kbot h005-evaluate` (one time) and `kbot h005-research-check`; go/no-go deferred to it; §0.1, §7.6, §7.7, §12, Appendices A–B.
- **v2.6.2 (2026-12-02):** owner's selective-bet scan tested — inconclusive; H-005 candidate; §7.7.
- **v2.6.1 (2026-12-02):** direction (guess-each-window) model built — equal to the market, not profitable; §7.7.
- **v2.6 (2026-12-02):** deep exploratory analysis of the recordings — no edge; Kalshi leads our feeds (D-032 answered); makers ≈ 0 (D-037); go/no-go with the owner; §0.1, §7.7, §12.
- **v2.5.3 (2026-12-01):** calibration confirmed on the owner's Mac; liquidity-reward check — none on KXBTC15M; §0.1, §7.7.
- **v2.5.2 (2026-12-01):** D-033 calibration run (no robust mispricing); exploratory spread findings; §0.1, §7.7.
- **v2.5.1 (2026-12-01):** `kbot market-calibration` built (D-033); §0.1, §7.8, Appendix A.
- **v2.5 (2026-12-01):** Holdout P result — H-001 FAIL, H-002 FAIL; strategy family 1 ruled out; §0.1, §7.7, §12.
- **v2.4.1 (2026-12-01):** market-making study added (D-037), run alongside the D-032 speed-gap study; §0.1, §7.8, Appendix B.
- **v2.4 (2026-12-01):** Stages 1 and 2 accepted (D-035, D-036); Holdout P evaluation unlocked; measured data volume; §0.1, §10.1, §12, Appendix B.
- **v2.3.1–v2.3.2 (2026-11-30):** `kbot record-spot` built (Coinbase Exchange public feed, VERIFIED_FACTS §10); tests pass 5/5 on the owner's Mac; §4.2, Appendix A.
- **v2.3 (2026-11-30):** adopted spot price recorder, Kalshi-vs-BRTI lag study and market calibration study (D-031…D-033); recorded what was not adopted (D-034); §4.2, §7.8, Appendices.
- **v2.2.1 (2026-11-30):** spec is now updated continuously, not only at stage end (rule 9).
- **v2.2 (2026-11-30):** stage status table, rule to keep the spec current, recorder rules, Postgres.app, holdout rules and research results, per-stage outcomes, Appendices A–B.
- **v2.1 (2026-11-28):** Stage 0 corrections to §3 and settlement facts.
- **v2 :** revised spec superseding the v1 handoff.
