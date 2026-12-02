# First-90-second trend vs result (2026-12-02, exploratory)

Question: when BRTI rises (falls) over the first 90 s of a KXBTC15M window, how often does the window settle above (below) the target?
Research data only; Holdout P (closes Nov 1-28) skipped, its BRTI days never loaded.

```
W=~/work; D=~/Documents/Projects/KalshiBTCTrader/data      # adjust
cd $W && python3 <repo>/scripts/research/deep_2026-12-02/meta.py $D/raw          # markets.json
for f in $D/raw/2026-1*/[0-2][0-9]/cfbenchmarks_value__*.zst; do zstd -dc $f; done | <extract time,value> > rec_brti1.csv
python3 <this>/first90.py $W/rec_brti1.csv $W/markets.json   # -> docs/research/first90_trend_2026-12-02/first90.txt
ls $D/raw/2026-1*/*/ticker__*.zst | xargs -P4 -n19 python3 tick90.py > tick90_parts.txt
python3 pay90.py                                            # -> first90_price.txt
```
