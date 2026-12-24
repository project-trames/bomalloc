# Linux aarch64 allocator comparison

3 independent processes per cell, scale 1. See [raw measurements](raw.csv) and [environment](environment.json).

## Median elapsed nanoseconds per operation

Lower is better. Relative throughput divides the competitor's time by bomalloc's time. A value above 1 means bomalloc ran faster.

| Case | Threads | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | bo MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tiny | 1 | 7.06 | 2.04 | 2.39 | 5.42 | 0.29× | 0.34× | 0.1 |
| hot | 1 | 7.42 | 2.03 | 2.48 | 5.56 | 0.27× | 0.33× | 0.6 |
| page | 1 | 7.45 | 6.86 | 3.90 | 14.68 | 0.92× | 0.52× | 2.3 |
| bulk | 1 | 10.18 | 3.22 | 10.89 | 9.39 | 0.32× | 1.07× | 2.0 |
| mixed | 1 | 27.84 | 12.91 | 15.48 | 30.64 | 0.46× | 0.56× | 0.4 |
| mixed | 2 | 18.92 | 10.87 | 16.36 | 17.38 | 0.57× | 0.86× | 3.3 |
| mixed | 4 | 13.45 | 6.99 | 5.60 | 9.43 | 0.52× | 0.42× | 0.6 |
| mixed | 8 | 12.97 | 7.84 | 5.23 | 9.28 | 0.60× | 0.40× | 2.0 |
| latency | 1 | 28.28 | 15.77 | 20.06 | 31.39 | 0.56× | 0.71× | 0.3 |
| latency | 4 | 13.18 | 7.56 | 6.02 | 9.90 | 0.57× | 0.46× | 2.0 |
| medium | 1 | 21.22 | 57.90 | 49.52 | 26.65 | 2.73× | 2.33× | 0.7 |
| aligned | 1 | 14.45 | 28.98 | 23.95 | 46.39 | 2.01× | 1.66× | 9.5 |
| zero | 1 | 116.98 | 99.83 | 130.82 | 131.28 | 0.85× | 1.12× | 1.9 |
| resize | 1 | 367.69 | 345.92 | 549.87 | 87.72 | 0.94× | 1.50× | 1.6 |
| large | 1 | 293925.53 | 7442.81 | 17559.18 | 17161.71 | 0.03× | 0.06× | 1.0 |
| handoff | 2 | 76.25 | 79.04 | 78.39 | 77.69 | 1.04× | 1.03× | 1.4 |
| fanout | 5 | 47.30 | 36.01 | 32.69 | 101.07 | 0.76× | 0.69× | 1.5 |
| fanin | 5 | 52.77 | 54.84 | 42.60 | 51.35 | 1.04× | 0.81× | 0.3 |
| ring | 4 | 88.64 | 85.66 | 84.04 | 89.24 | 0.97× | 0.95× | 1.1 |
| churn | 1 | 131.60 | 132.02 | 152.31 | 134.76 | 1.00× | 1.16× | 4.9 |

## Sampled mixed-operation latency in nanoseconds

Median of each process's percentiles. Timing includes clock overhead.

| Threads | Allocator | p50 | p99 |
| ---: | --- | ---: | ---: |
| 1 | bo | 42 | 500 |
| 1 | mi | 41 | 125 |
| 1 | je | 42 | 167 |
| 1 | sys | 42 | 209 |
| 4 | bo | 42 | 541 |
| 4 | mi | 42 | 250 |
| 4 | je | 42 | 167 |
| 4 | sys | 42 | 250 |

## Resident growth over process baseline in MiB

Sampled after touching 64 MiB, after freeing, after 200 ms idle, after explicit trim and after releasing survivors and trimming again. RSS can include reclaimable pages.

| Case | Allocator | Full | Freed | Idle | Trim | Final |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| burst | bo | 64.51 | 64.13 | 64.13 | 0.00 | 0.00 |
| burst | mi | 70.39 | 70.02 | 70.02 | 4.02 | 4.02 |
| burst | je | 65.51 | 65.13 | 65.13 | 1.14 | 1.14 |
| burst | sys | 64.63 | 64.25 | 64.25 | 0.00 | 0.01 |
| pinned | bo | 64.51 | 64.14 | 64.14 | 64.14 | 0.01 |
| pinned | mi | 70.39 | 70.02 | 70.02 | 70.02 | 4.02 |
| pinned | je | 65.52 | 65.14 | 65.14 | 17.15 | 1.15 |
| pinned | sys | 64.63 | 64.26 | 64.26 | 2.01 | 0.01 |
