# Linux aarch64 · aarch64

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| tiny | 1 | 2.38 | 2.79 | 10.76 |
| hot | 1 | 2.46 | 3.00 | 10.72 |
| hot | 4 | 0.66 | 0.93 | 112.54 |
| page | 1 | 2.42 | 5.24 | 10.80 |
| bulk | 1 | 4.10 | 3.04 | 15.03 |
| bulk | 4 | 1.38 | 1.02 | 124.83 |
| small-random | 1 | 6.40 | 17.75 | 27.24 |
| small-random | 4 | 2.49 | 5.09 | 178.44 |
| boundaries | 1 | 8.46 | 18.68 | 31.97 |
| mixed | 1 | 6.93 | 10.76 | 26.38 |
| mixed | 2 | 3.78 | 5.87 | 121.12 |
| mixed | 4 | 2.27 | 3.23 | 174.54 |
| mixed | 8 | 2.17 | 2.93 | 314.13 |
| latency | 1 | 562.50 | 562.50 | 583.00 |
| latency | 4 | 583.50 | 479.00 | 37104.50 |
| medium | 1 | 6.97 | 8.34 | 32.54 |
| medium | 4 | 2.24 | 3.00 | 160.60 |
| aligned | 1 | 6.38 | 9.97 | 19.45 |
| zero | 1 | 93.80 | 99.04 | 129.06 |
| resize | 1 | 370.13 | 499.79 | 45.61 |
| large | 1 | 7498.48 | 295442.79 | 9332.76 |
| large-random | 1 | 23366.22 | 741111.88 | 114313.59 |
| large-random | 4 | 12197.76 | 257692.33 | 41693.99 |
| medium-random | 1 | 487.23 | 377.62 | 284.53 |
| medium-random | 4 | 210.65 | 414.29 | 400.15 |
| huge | 1 | 281509.77 | 3399528.94 | 2095492.01 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| remote | 1 | 3.39 | 2.16 | 7.82 |
| remote | 4 | 1.32 | 1.37 | 35.23 |
| striped | 4 | 1.35 | 9.17 | 42.69 |
| shuffled | 1 | 5.02 | 14.64 | 37.36 |
| shuffled | 4 | 4.02 | 8.01 | 62.19 |
| handoff | 2 | 77.82 | 79.14 | 81.92 |
| fanout | 5 | 26.52 | 52.80 | 111.55 |
| fanin | 5 | 36.45 | 54.75 | 110.48 |
| ring | 4 | 83.99 | 86.79 | 90.70 |
| churn | 1 | 132.99 | 125.17 | 138.96 |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| json | 1 | 314.10 | 292.23 | 369.28 |
| json | 4 | 100.95 | 86.72 | 2031.12 |
| index | 1 | 460.41 | 448.12 | 510.56 |
| index | 4 | 136.41 | 130.05 | 1348.71 |
| tree | 1 | 5.58 | 4.51 | 14.08 |
| tree | 4 | 2.25 | 1.43 | 124.57 |
| messages | 2 | 53.22 | 91.69 | 193.01 |
| messages | 5 | 99.73 | 124.91 | 218.96 |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| burst | 1 | 6.43 | 1.08 | 1.06 |
| pinned | 1 | 13.77 | 64.21 | 64.58 |
| fragmented | 1 | 39.29 | 67.98 | 65.45 |
| large-live | 1 | 31.39 | 0.07 | 2.07 |
| idle-workers | 64 | 2.66 | 4.09 | 1.56 |
| idle-mixed | 16 | 36.78 | 36.12 | 1.38 |
| large-wave | 4 | 31.27 | 0.16 | 2.07 |
