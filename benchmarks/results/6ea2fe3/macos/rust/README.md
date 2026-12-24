# Darwin arm64 · arm

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| tiny | 1 | 2.26 | 2.45 | 9.01 |
| hot | 1 | 2.31 | 2.63 | 9.16 |
| hot | 4 | 0.63 | 0.81 | 145.43 |
| page | 1 | 2.28 | 4.83 | 8.96 |
| bulk | 1 | 3.60 | 3.05 | 13.50 |
| bulk | 4 | 1.16 | 1.00 | 114.92 |
| small-random | 1 | 5.11 | 16.50 | 23.24 |
| small-random | 4 | 1.88 | 4.72 | 164.57 |
| boundaries | 1 | 6.47 | 17.52 | 26.79 |
| mixed | 1 | 4.88 | 10.24 | 21.77 |
| mixed | 2 | 3.53 | 5.82 | 95.38 |
| mixed | 4 | 1.84 | 3.20 | 144.78 |
| mixed | 8 | 1.30 | 2.57 | 234.84 |
| latency | 1 | 84.00 | 83.50 | 270.50 |
| latency | 4 | 125.00 | 83.00 | 35917.00 |
| medium | 1 | 5.11 | 8.98 | 27.41 |
| medium | 4 | 1.58 | 3.52 | 119.81 |
| aligned | 1 | 5.46 | 8.34 | 13.61 |
| zero | 1 | 109.40 | 109.88 | 135.70 |
| resize | 1 | 269.54 | 414.92 | 37.98 |
| large | 1 | 2445.07 | 103203.86 | 2990.68 |
| large-random | 1 | 22041.01 | 239693.03 | 24718.02 |
| large-random | 4 | 13584.96 | 98305.99 | 11621.83 |
| medium-random | 1 | 314.66 | 1257.58 | 200.48 |
| medium-random | 4 | 124.48 | 728.42 | 241.74 |
| huge | 1 | 107888.90 | 1120053.40 | 118095.49 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| remote | 1 | 3.18 | 3.01 | 4.83 |
| remote | 4 | 1.12 | 1.73 | 31.22 |
| striped | 4 | 1.10 | 11.09 | 35.58 |
| shuffled | 1 | 2.66 | 12.21 | 29.53 |
| shuffled | 4 | 3.44 | 6.51 | 48.08 |
| handoff | 2 | 7.05 | 15.12 | 96.42 |
| fanout | 5 | 11.36 | 34.87 | 93.25 |
| fanin | 5 | 13.10 | 18.10 | 91.94 |
| ring | 4 | 10.30 | 12.17 | 67.04 |
| churn | 1 | 33.99 | 34.03 | 43.88 |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| json | 1 | 308.22 | 292.19 | 363.19 |
| json | 4 | 97.22 | 89.75 | 1763.69 |
| index | 1 | 452.04 | 437.22 | 507.78 |
| index | 4 | 134.17 | 126.05 | 1174.93 |
| tree | 1 | 5.79 | 4.67 | 12.83 |
| tree | 4 | 2.11 | 1.52 | 91.46 |
| messages | 2 | 42.31 | 68.39 | 155.48 |
| messages | 5 | 48.66 | 100.68 | 162.94 |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| burst | 1 | 7.44 | 64.75 | 65.19 |
| pinned | 1 | 65.48 | 64.78 | 65.22 |
| fragmented | 1 | 70.38 | 70.66 | 67.23 |
| large-live | 1 | 31.11 | 87.62 | 64.48 |
| idle-workers | 64 | 2.30 | 5.96 | 3.17 |
| idle-mixed | 16 | 42.81 | 66.00 | 32.22 |
| large-wave | 4 | 30.08 | 350.33 | 257.89 |
