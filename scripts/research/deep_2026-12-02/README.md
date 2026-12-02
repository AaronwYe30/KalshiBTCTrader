# Deep analysis 2026-12-02 (exploratory, research period E only)

Report: `docs/research/DEEP_ANALYSIS_2026-12-02.md`. Outputs: `docs/research/deep_2026-12-02/*.txt`.

Stdlib plus numpy, and the `zstd` command. All working files go to `$DEEP_WORK` (default `~/work`); it needs ~2 GB. Raw data is read only, never changed.

```
export DEEP_WORK=~/work KBOT_DATA=~/Documents/Projects/KalshiBTCTrader/data   # adjust
cd $DEEP_WORK && cp <this folder>/*.py .
ls -d $KBOT_DATA/raw/2026-1*/[0-2][0-9] | sed "s#$KBOT_DATA/raw/##" | sort | head -n -1 > hours_closed.txt   # skip the hour being written
cd $KBOT_DATA/raw && xargs -P4 -I{} python3 $DEEP_WORK/ext.py {} $DEEP_WORK/ext < $DEEP_WORK/hours_closed.txt   # 1. compact CSVs
cd $DEEP_WORK && python3 meta.py $KBOT_DATA/raw && python3 spot.py $KBOT_DATA/spot/raw                       # 2. market meta, Coinbase
mkdir -p top && python3 book.py $KBOT_DATA/raw hours_closed.txt 0 $(wc -l < hours_closed.txt) top $(( $(date +%s)+100000 ))   # 3. top of book
```

Step 3 was run in four parallel chunks with a one-hour warm-up each. With one chunk, the `build.py` chunk map must be changed to match.

Then:

```
python3 build.py && python3 sanity.py && python3 b_engine.py
python3 a_maker.py; python3 c1_calib.py; python3 c2_taker.py; python3 d_leadlag.py; python3 d2_cb_kalshi.py
python3 e_fav.py; python3 f_flow.py; python3 g_extra.py; python3 h_event.py; python3 h2_event_cb.py
```

| Script | What it does |
|---|---|
| ext.py | BRTI 1 Hz / 5 Hz, KXBTC15M ticker, trades, lifecycle, per hour |
| book.py | top-of-book rebuild from orderbook_delta; resumable |
| build.py | per-market npz files plus BRTI arrays |
| sanity.py | settlement recompute; book vs ticker agreement |
| b_engine.py | Model 0 at every received 5 Hz tick, plus the book at +0…5000 ms |
| a_maker.py | taker vs maker realized P&L |
| c1_calib.py | Model 0 vs book mid, by time to close |
| c2_taker.py | 59 taker variants with latency |
| d_leadlag.py, d2_cb_kalshi.py | lead–lag: Kalshi vs BRTI, Coinbase vs BRTI, Coinbase vs Kalshi |
| h_event.py, h2_event_cb.py | event studies (independent check of the lead–lag) |
| e_fav.py | late favourites, recordings and research P |
| f_flow.py | order flow and book imbalance |
| g_extra.py | lock trades, open minute, measured delays |

Holdout rules: these scripts read only recordings from 2026-11-29 onward (research E) and research P (Sep 23–Oct 31, filtered in e_fav.py). Never run them on January data before the Holdout E evaluation.
