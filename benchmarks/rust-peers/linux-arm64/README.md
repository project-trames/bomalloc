# Linux aarch64 · Apple M6 (Lima VM)

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| tiny | 1 | 2.47 | 2.78 | 11.13 |
| hot | 1 | 2.43 | 3.08 | 11.32 |
| hot | 4 | 0.67 | 0.99 | 113.53 |
| page | 1 | 2.38 | 5.16 | 11.30 |
| bulk | 1 | 4.07 | 3.25 | 15.38 |
| bulk | 4 | 1.27 | 1.05 | 123.41 |
| small-random | 1 | 6.22 | 18.83 | 28.72 |
| small-random | 4 | 2.56 | 5.24 | 180.42 |
| boundaries | 1 | 8.13 | 19.27 | 34.26 |
| mixed | 1 | 7.29 | 11.16 | 27.11 |
| mixed | 2 | 3.91 | 6.09 | 123.04 |
| mixed | 4 | 2.25 | 3.33 | 172.77 |
| mixed | 8 | 2.16 | 3.04 | 319.70 |
| latency | 1 | 500.00 | 541.50 | 562.50 |
| latency | 4 | 583.50 | 458.00 | 36187.50 |
| medium | 1 | 6.08 | 8.21 | 34.34 |
| medium | 4 | 2.29 | 3.09 | 160.17 |
| aligned | 1 | 6.00 | 10.29 | 18.62 |
| zero | 1 | 91.59 | 99.34 | 126.22 |
| resize | 1 | 361.21 | 516.96 | 38.92 |
| large | 1 | 7775.95 | 293275.90 | 9349.76 |
| large-random | 1 | 21308.25 | 737482.73 | 119206.35 |
| large-random | 4 | 12721.97 | 265714.05 | 48761.06 |
| medium-random | 1 | 502.04 | 360.02 | 292.21 |
| medium-random | 4 | 211.79 | 416.35 | 406.46 |
| huge | 1 | 279208.08 | 3413479.10 | 2100531.95 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| remote | 1 | 3.45 | 2.21 | 7.94 |
| remote | 4 | 1.19 | 1.30 | 33.85 |
| striped | 4 | 1.30 | 9.01 | 42.89 |
| shuffled | 1 | 5.00 | 14.53 | 37.42 |
| shuffled | 4 | 3.95 | 7.99 | 61.96 |
| handoff | 2 | 75.99 | 80.91 | 84.17 |
| fanout | 5 | 26.78 | 53.86 | 112.05 |
| fanin | 5 | 36.21 | 54.45 | 109.63 |
| ring | 4 | 84.29 | 87.66 | 90.27 |
| churn | 1 | 128.14 | 125.98 | 135.74 |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| json | 1 | 318.65 | 310.33 | 394.79 |
| json | 4 | 104.16 | 87.70 | 2049.91 |
| index | 1 | 459.86 | 449.95 | 524.12 |
| index | 4 | 140.70 | 133.11 | 1354.41 |
| tree | 1 | 5.48 | 4.42 | 14.29 |
| tree | 4 | 2.30 | 1.45 | 124.74 |
| messages | 2 | 53.39 | 90.60 | 195.65 |
| messages | 5 | 100.60 | 125.23 | 218.67 |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| burst | 1 | 6.43 | 1.08 | 1.06 |
| pinned | 1 | 13.77 | 64.21 | 64.58 |
| fragmented | 1 | 39.29 | 67.98 | 65.45 |
| large-live | 1 | 31.39 | 0.07 | 2.07 |
| idle-workers | 64 | 2.82 | 4.05 | 1.56 |
| idle-mixed | 16 | 36.77 | 36.14 | 1.38 |
| large-wave | 4 | 31.29 | 0.16 | 2.07 |
