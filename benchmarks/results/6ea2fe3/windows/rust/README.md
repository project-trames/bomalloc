# Windows AMD64 · Intel64 Family 6 Model 151 Stepping 2, GenuineIntel

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| tiny | 1 | 3.23 | 2.86 | 19.68 |
| hot | 1 | 3.17 | 3.46 | 19.65 |
| hot | 4 | 0.89 | 0.89 | 127.18 |
| page | 1 | 3.23 | 5.23 | 19.74 |
| bulk | 1 | 5.60 | 5.11 | 17.66 |
| bulk | 4 | 1.48 | 1.35 | 140.74 |
| small-random | 1 | 8.55 | 23.52 | 31.01 |
| small-random | 4 | 4.94 | 6.60 | 145.60 |
| boundaries | 1 | 11.55 | 24.57 | 37.03 |
| mixed | 1 | 7.31 | 15.32 | 30.01 |
| mixed | 2 | 3.85 | 8.06 | 88.84 |
| mixed | 4 | 2.21 | 4.39 | 144.32 |
| mixed | 8 | 1.65 | 2.77 | 175.02 |
| latency | 1 | 700.00 | 750.00 | 850.00 |
| latency | 4 | 1050.00 | 900.00 | 24000.00 |
| medium | 1 | 8.33 | 15.54 | 35.71 |
| medium | 4 | 2.39 | 4.54 | 193.53 |
| aligned | 1 | 10.81 | 17.94 | 22.16 |
| zero | 1 | 291.74 | 302.39 | 261.35 |
| resize | 1 | 180.83 | 439.60 | 88.12 |
| large | 1 | 2991.31 | 6636.23 | 292980.57 |
| large-random | 1 | 43007.03 | 104237.50 | 736557.81 |
| large-random | 4 | 20403.42 | 37324.95 | 328274.46 |
| medium-random | 1 | 806.26 | 417.24 | 2483.76 |
| medium-random | 4 | 262.66 | 165.33 | 3054.31 |
| huge | 1 | 243426.04 | 288561.46 | 2821709.38 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| remote | 1 | 6.49 | 8.27 | 11.90 |
| remote | 4 | 1.84 | 3.89 | 64.20 |
| striped | 4 | 2.57 | 8.30 | 45.17 |
| shuffled | 1 | 7.12 | 9.95 | 47.37 |
| shuffled | 4 | 6.91 | 5.91 | 58.13 |
| handoff | 2 | 7.36 | 33.71 | 77.14 |
| fanout | 5 | 8.34 | 56.08 | 72.41 |
| fanin | 5 | 10.10 | 14.76 | 133.22 |
| ring | 4 | 6.53 | 26.48 | 119.47 |
| churn | 1 | 98.50 | 117.34 | 120.05 |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| json | 1 | 423.21 | 394.97 | 736.44 |
| json | 4 | 115.40 | 102.83 | 2381.41 |
| index | 1 | 632.86 | 602.28 | 731.85 |
| index | 4 | 168.47 | 161.26 | 1594.90 |
| tree | 1 | 6.93 | 5.55 | 19.67 |
| tree | 4 | 2.75 | 1.45 | 133.43 |
| messages | 2 | 63.51 | 132.13 | 223.81 |
| messages | 5 | 79.24 | 136.00 | 251.41 |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| burst | 1 | 7.50 | 64.64 | 1.40 |
| pinned | 1 | 65.39 | 64.64 | 65.19 |
| fragmented | 1 | 68.57 | 68.10 | 65.74 |
| large-live | 1 | 31.44 | 64.21 | 2.04 |
| idle-workers | 64 | 2.43 | 3.86 | 1.15 |
| idle-mixed | 16 | 36.37 | 35.84 | 0.93 |
| large-wave | 4 | 30.34 | 256.50 | 2.02 |
