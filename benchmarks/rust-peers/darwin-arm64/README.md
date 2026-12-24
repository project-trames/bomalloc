# Darwin arm64 · Apple M6

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| tiny | 1 | 2.22 | 2.69 | 9.08 |
| hot | 1 | 2.27 | 2.73 | 9.23 |
| hot | 4 | 0.62 | 0.88 | 110.73 |
| page | 1 | 2.24 | 4.82 | 9.12 |
| bulk | 1 | 3.60 | 3.06 | 13.44 |
| bulk | 4 | 1.16 | 0.99 | 118.02 |
| small-random | 1 | 4.96 | 16.47 | 23.64 |
| small-random | 4 | 1.89 | 4.63 | 165.29 |
| boundaries | 1 | 6.38 | 16.95 | 27.59 |
| mixed | 1 | 5.05 | 9.86 | 22.31 |
| mixed | 2 | 3.04 | 5.62 | 94.34 |
| mixed | 4 | 1.78 | 3.12 | 143.51 |
| mixed | 8 | 1.14 | 2.40 | 233.70 |
| latency | 1 | 104.50 | 84.00 | 271.00 |
| latency | 4 | 125.00 | 83.00 | 40562.50 |
| medium | 1 | 5.75 | 7.83 | 27.91 |
| medium | 4 | 1.61 | 3.47 | 122.30 |
| aligned | 1 | 5.47 | 8.81 | 14.10 |
| zero | 1 | 104.61 | 111.40 | 137.94 |
| resize | 1 | 274.17 | 400.27 | 35.52 |
| large | 1 | 2436.04 | 103100.95 | 2883.75 |
| large-random | 1 | 20926.68 | 262403.48 | 26635.26 |
| large-random | 4 | 14408.49 | 101187.32 | 11888.81 |
| medium-random | 1 | 319.93 | 1266.20 | 177.68 |
| medium-random | 4 | 129.79 | 749.27 | 250.35 |
| huge | 1 | 104467.01 | 1014347.66 | 113197.05 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| remote | 1 | 3.53 | 3.15 | 4.97 |
| remote | 4 | 1.13 | 1.47 | 33.84 |
| striped | 4 | 1.19 | 7.69 | 36.36 |
| shuffled | 1 | 2.84 | 11.88 | 28.67 |
| shuffled | 4 | 3.29 | 6.31 | 47.84 |
| handoff | 2 | 7.23 | 14.30 | 94.65 |
| fanout | 5 | 11.47 | 35.39 | 91.66 |
| fanin | 5 | 13.58 | 18.27 | 91.70 |
| ring | 4 | 10.75 | 13.22 | 65.63 |
| churn | 1 | 35.06 | 32.08 | 42.94 |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| json | 1 | 307.97 | 289.98 | 356.27 |
| json | 4 | 97.61 | 90.91 | 1740.44 |
| index | 1 | 453.54 | 438.96 | 493.87 |
| index | 4 | 135.26 | 125.77 | 1173.96 |
| tree | 1 | 6.04 | 4.68 | 12.85 |
| tree | 4 | 2.42 | 1.54 | 92.07 |
| messages | 2 | 42.68 | 70.68 | 155.25 |
| messages | 5 | 49.52 | 98.45 | 162.92 |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| burst | 1 | 7.45 | 64.70 | 65.19 |
| pinned | 1 | 65.50 | 64.73 | 65.22 |
| fragmented | 1 | 70.38 | 70.61 | 67.22 |
| large-live | 1 | 31.11 | 87.59 | 64.48 |
| idle-workers | 64 | 2.31 | 5.91 | 3.17 |
| idle-mixed | 16 | 42.78 | 65.98 | 32.22 |
| large-wave | 4 | 30.08 | 350.31 | 257.89 |
