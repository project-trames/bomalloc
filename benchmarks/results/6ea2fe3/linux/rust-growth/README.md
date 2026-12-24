# Linux aarch64 · aarch64

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| resize | 1 | 338.74 | 479.65 | 39.84 |
| resize-8 | 1 | 442.98 | 581.65 | 407.73 |
| resize-64 | 1 | 476.53 | 1907.53 | 1862.26 |
| resize-256 | 1 | 660.34 | 2059.16 | 3122.35 |
| regrow | 1 | 20.46 | 1807.32 | 10.06 |

## Ownership transfer and thread lifetime

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |

## Rust applications using the global allocator

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |

## Idle RSS increase (MiB)

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
