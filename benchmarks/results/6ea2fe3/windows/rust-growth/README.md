# Windows AMD64 · Intel64 Family 6 Model 151 Stepping 2, GenuineIntel

[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)

## Rust allocation workloads

Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).

| Workload | Threads | bomalloc | ferroc | talc |
| --- | ---: | ---: | ---: | ---: |
| resize | 1 | 182.77 | 442.68 | 88.33 |
| resize-8 | 1 | 412.14 | 508.81 | 404.15 |
| resize-64 | 1 | 726.40 | 962.50 | 5529.24 |
| resize-256 | 1 | 983.02 | 1127.22 | 8614.81 |
| regrow | 1 | 33.73 | 2006.91 | 18.38 |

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
