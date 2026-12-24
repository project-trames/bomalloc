# Darwin arm64 allocator comparison

3 independent processes per cell, scale 1. See [raw measurements](raw.csv) and [environment](environment.json).

## Median elapsed nanoseconds per operation

Lower is better. Relative throughput divides the competitor's time by bomalloc's time. A value above 1 means bomalloc ran faster.

| Case | Threads | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | bo MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tiny | 1 | 8.94 | 2.55 | 6.63 | 6.97 | 0.29× | 0.74× | 1.6 |
| hot | 1 | 8.91 | 2.53 | 6.16 | 9.25 | 0.28× | 0.69× | 2.5 |
| page | 1 | 8.96 | 6.89 | 8.10 | 15.84 | 0.77× | 0.90× | 0.1 |
| bulk | 1 | 11.98 | 4.28 | 14.69 | 11.20 | 0.36× | 1.23× | 9.1 |
| mixed | 1 | 26.08 | 14.29 | 20.50 | 37.37 | 0.55× | 0.79× | 2.7 |
| mixed | 2 | 16.56 | 10.28 | 12.80 | 43.27 | 0.62× | 0.77× | 8.3 |
| mixed | 4 | 15.24 | 8.15 | 8.13 | 38.39 | 0.53× | 0.53× | 1.8 |
| mixed | 8 | 10.55 | 6.29 | 5.92 | 34.48 | 0.60× | 0.56× | 1.7 |
| latency | 1 | 22.05 | 17.68 | 22.88 | 35.86 | 0.80× | 1.04× | 5.7 |
| latency | 4 | 14.96 | 9.63 | 8.16 | 42.28 | 0.64× | 0.55× | 2.1 |
| medium | 1 | 23.30 | 47.25 | 75.25 | 61.69 | 2.03× | 3.23× | 0.1 |
| aligned | 1 | 14.21 | 25.81 | 25.59 | 31.37 | 1.82× | 1.80× | 12.6 |
| zero | 1 | 141.98 | 124.07 | 256.91 | 214.36 | 0.87× | 1.81× | 7.4 |
| resize | 1 | 371.40 | 405.36 | 468.46 | 831.15 | 1.09× | 1.26× | 16.5 |
| large | 1 | 126570.96 | 4219.40 | 6762.70 | 5432.62 | 0.03× | 0.05× | 0.1 |
| handoff | 2 | 20.88 | 7.87 | 14.28 | 28.42 | 0.38× | 0.68× | 3.2 |
| fanout | 5 | 46.42 | 41.69 | 24.79 | 53.12 | 0.90× | 0.53× | 1.0 |
| fanin | 5 | 28.37 | 22.33 | 36.01 | 32.64 | 0.79× | 1.27× | 3.5 |
| ring | 4 | 22.85 | 18.23 | 16.50 | 24.13 | 0.80× | 0.72× | 1.1 |
| churn | 1 | 45.07 | 47.45 | 50.72 | 49.96 | 1.05× | 1.13× | 19.5 |

## Sampled mixed-operation latency in nanoseconds

Median of each process's percentiles. Timing includes clock overhead.

| Threads | Allocator | p50 | p99 |
| ---: | --- | ---: | ---: |
| 1 | bo | 41 | 125 |
| 1 | mi | 0 | 125 |
| 1 | je | 41 | 167 |
| 1 | sys | 42 | 125 |
| 4 | bo | 42 | 417 |
| 4 | mi | 41 | 417 |
| 4 | je | 41 | 167 |
| 4 | sys | 125 | 1125 |

## Resident growth over process baseline in MiB

Sampled after touching 64 MiB, after freeing, after 200 ms idle, after explicit trim and after releasing survivors and trimming again. RSS can include reclaimable pages.

| Case | Allocator | Full | Freed | Idle | Trim | Final |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| burst | bo | 64.92 | 64.92 | 64.92 | 0.41 | 0.41 |
| burst | mi | 69.16 | 69.16 | 69.16 | 69.16 | 69.16 |
| burst | je | 65.95 | 65.95 | 65.95 | 2.00 | 2.00 |
| burst | sys | 64.64 | 64.70 | 64.70 | 64.70 | 64.70 |
| pinned | bo | 64.92 | 64.95 | 64.95 | 64.95 | 0.44 |
| pinned | mi | 69.17 | 69.20 | 69.20 | 69.20 | 69.20 |
| pinned | je | 65.95 | 65.98 | 65.98 | 6.03 | 2.03 |
| pinned | sys | 64.64 | 64.73 | 64.73 | 64.73 | 64.73 |
