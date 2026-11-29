# Research log (pre-registration)

Every hypothesis is written here **before** it is evaluated on the holdout (SPEC §7.2). Never edit an entry
after its holdout result is known; add a new entry instead. Count every variant tried.

| # | Date | Hypothesis | Model / features | Parameters fixed in advance | Metric and pass threshold | Data split | Variants tried so far | Holdout result |
|---|------|-----------|------------------|-----------------------------|---------------------------|------------|-----------------------|----------------|
| H-001 | _tbd_ | Model 0 (SPEC §5.1) beats the market mid on log loss in at least one time-to-close bucket | Model 0, realized σ from trailing BRTI | σ window, buckets — _owner to fix_ | log-loss difference vs mid, day-block bootstrap CI excludes 0 | train/validation per HOLDOUT.md | 0 | — |
