# Allocator comparison, 2026-12-24

[All throughput ratios and paired wins](tables.md) · [Offline chart in Chinese](index.html) · [Workload definitions and commands](../README.md)

Open `index.html` from a checkout to filter by machine, allocator and
workload. The chart contains all three sets of medians and needs no server.
The CSV files contain every recorded trial.

## What we ran

[Source b0300c8](https://github.com/project-trames/bomalloc/tree/b0300c88098a23e450c85d078e6a3bf25c97bcb9)
compares bomalloc, mimalloc 3.7.3, tikv-jemallocator 0.8.0 and the system
allocator. Each of 55 configurations ran eight times per allocator in
fresh processes, at scale four with seed 1729. Each allocator occupied
each position twice. Three environments yielded 5,280 process samples.
All used the same workload sources, lockfile, runner and SQLite 3.55.0.

| Environment | CPU allocation | OS pages | Measurements |
| --- | --- | ---: | --- |
| [macOS ARM64](darwin-arm64/README.md) | Apple M6, 12 logical CPUs | 16 KiB | [CSV](darwin-arm64/raw.csv) · [environment](darwin-arm64/environment.json) |
| [Linux ARM64](linux-arm64/README.md) | Lima VM on the same Mac, 6 vCPUs | 4 KiB | [CSV](linux-arm64/raw.csv) · [environment](linux-arm64/environment.json) |
| [Linux x86-64](linux-x86_64/README.md) | AMD EPYC 7763, 2 CPUs reported by the [runner](https://github.com/project-trames/bomalloc/actions/runs/51524576148) | 4 KiB | [CSV](linux-x86_64/raw.csv) · [environment](linux-x86_64/environment.json) |

The Mac and Lima runs were sequential. The shared x86-64 runner used
a different Rust compiler, C compiler and libc. Four or more workers
oversubscribe its two CPUs. Compare allocators within an environment.
No CPU affinity, frequency locking or scheduler isolation was applied.

## Throughput

Each cell counts **faster / within 5% / slower** for bomalloc. Divide
the peer's median time per operation by bomalloc's median. The middle
band includes 0.95 through 1.05. It is a descriptive threshold. Each
thread count contributes one entry. The 46 entries include 24 Rust
allocation tests, 10 ownership and thread tests, eight whole-program
Rust cases and four C API cases including SQLite. These correlated
workloads have different units and cannot predict a single speedup.

| Environment | vs mimalloc | vs jemalloc | vs System |
| --- | ---: | ---: | ---: |
| macOS ARM64 | 29 / 4 / 13 | 39 / 5 / 2 | 42 / 1 / 3 |
| Linux ARM64 | 21 / 4 / 21 | 31 / 10 / 5 | 38 / 1 / 7 |
| Linux x86-64 | 30 / 2 / 14 | 26 / 12 / 8 | 37 / 0 / 9 |

Selected ratios below give **vs mimalloc / vs jemalloc**. Above 1 means
higher throughput for bomalloc. See [all rows](tables.md) and the machine
reports for the underlying nanoseconds and relative median absolute deviations.

| Workload | macOS ARM64 | Linux ARM64 | Linux x86-64 |
| --- | ---: | ---: | ---: |
| Mixed 8 B to 64 KiB, 4 workers | 2.05 / 1.90 | 1.77 / 1.50 | 2.03 / 1.82 |
| Shuffled remote frees, 4 workers | 4.57 / 1.06 | 4.16 / 1.20 | 5.50 / 1.32 |
| Four producers to one consumer | 0.84 / 1.72 | 1.38 / 1.14 | 0.60 / 0.92 |
| Owned Rust messages, 5 workers | 1.46 / 1.06 | 1.16 / 1.00 | 1.14 / 1.36 |
| Recursive Box tree, 1 worker | 0.50 / 1.53 | 0.50 / 1.42 | 0.78 / 0.99 |
| SQLite in memory | 0.92 / 0.95 | 0.82 / 0.87 | 1.06 / 0.89 |
| Repeated 17, 24 and 48 MiB requests | 0.39 / 1.02 | 0.06 / 0.98 | 0.08 / 0.99 |

Four-worker mixed allocation beat both peers in all eight rounds on each
platform. A shuffled free touches only allocator metadata in bomalloc.
The free-only timer excludes allocation and the final drain. Message
traffic includes queue costs, object construction and destruction.
The result depends on transfer direction and scheduling. For example,
jemalloc led six of ten ownership tests on the x86-64 runner.

The tree and SQLite results limit the conclusions we can draw from
the mixed test. Repeated requests above 16 MiB go straight to the
OS in this build. The cost of mapping and touching each page is
especially visible in both Linux environments.

## Tail latency

The two latency cases sample every 32nd mixed replacement. Values
below are **p99 / p99.9 in ns** for four workers, taking the median
of each process percentile. Per-machine reports also show one worker,
p50 and p95. The clock is part of the cost. Several macOS medians are
below its resolution. A zero reading does not mean free execution.

| Environment | bomalloc | mimalloc | jemalloc | System |
| --- | ---: | ---: | ---: | ---: |
| macOS ARM64 | 42 / 375 | 209 / 812 | 166 / 541.5 | 770.5 / 1854 |
| Linux ARM64 | 84 / 813 | 250 / 625 | 167 / 583 | 167 / 812.5 |
| Linux x86-64 | 145.5 / 2720 | 330.5 / 977 | 561 / 4243 | 280 / 3271 |

bomalloc recorded the lowest four-worker p99 in these runs. Its
p99.9 exceeded mimalloc's in both Linux environments. These samples
do not establish a bound on individual requests or pause time.

## Retention

Seven cases track changes from the initial process baseline. The table
shows **RSS growth in MiB after 200 ms idle**, before explicit collection.

| Workload | Environment | bomalloc | mimalloc | jemalloc | System |
| --- | --- | ---: | ---: | ---: | ---: |
| 64 MiB of 4 KiB objects, free all | macOS ARM64 | 7.44 | 69.12 | 65.94 | 64.67 |
| Same | Linux ARM64 | 6.36 | 70.01 | 65.13 | 64.25 |
| Same | Linux x86-64 | 6.36 | 70.61 | 66.14 | 0.12 |
| 256 MiB of large objects, free all | macOS ARM64 | 30.11 | 257.20 | 9.03 | 256.58 |
| Same | Linux ARM64 | 31.03 | 273.09 | 8.82 | 0.00 |
| Same | Linux x86-64 | 31.03 | 273.60 | 8.85 | 0.00 |

The small-object sweep gives up memory during frees. The hosted cache
can retain one 31.5 MiB region after a large wave. Explicit collection
reduced bomalloc's large-wave RSS delta to at most 0.05 MiB here.
With sparse live objects, collection can recover much less. In the
x86-64 fragmented case it left 37.8 MiB versus jemalloc's 23.0 MiB.

Darwin can retain reusable pages in RSS. For the 64 MiB burst,
bomalloc's physical footprint delta was 6.77 MiB at idle and 0.38 MiB
after collection. The equivalent pairs were 69.11 / 0.98 for mimalloc
and 65.96 / 1.97 for jemalloc. These snapshots say little about hours
of sustained load or a device under memory pressure.
