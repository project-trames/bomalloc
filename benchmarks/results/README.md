# Allocator comparison, 2026-12-24

[Offline chart in Chinese](index.html) · [Every ratio and paired win](tables.md) · [Workload definitions](../README.md) · [Address spans](../experiments/address.md) · [Linux page policies](../experiments/mapping.md)

Open `index.html` from a checkout to change the platform, comparison
allocator and workload. The viewer embeds the medians, including the
separate large-address trials. It needs no web server.

## What we ran

[Source a71311a](https://github.com/project-trames/bomalloc/tree/a71311afbd14eea98b2063110c3296f3bb552ad7)
compares bomalloc, mimalloc 3.7.3, tikv-jemallocator 0.8.0 and the system
allocator. Each of 55 configurations ran eight times per allocator in
fresh processes, at scale four with seed 1729. Each allocator occupied
each position twice. All 7,040 process samples used the same workload
sources, lockfile, runner and SQLite 3.55.0. The address and Linux
mapping trials use separate records.

| Environment | CPU allocation | OS pages | Measurements |
| --- | --- | ---: | --- |
| [macOS ARM64](darwin-arm64/README.md) | Apple M6, 12 logical CPUs | 16 KiB | [CSV](darwin-arm64/raw.csv) · [environment](darwin-arm64/environment.json) |
| [Linux ARM64](linux-arm64/README.md) | Lima VM on the same Mac, 6 vCPUs | 4 KiB | [CSV](linux-arm64/raw.csv) · [environment](linux-arm64/environment.json) |
| [Linux x86-64](linux-x86_64/README.md) | AMD EPYC 9V74, 2 vCPUs | 4 KiB | [CSV](linux-x86_64/raw.csv) · [environment](linux-x86_64/environment.json) |
| [Windows x86-64](windows-x86_64/README.md) | AMD EPYC 9V45, 2 vCPUs, MinGW | 4 KiB | [CSV](windows-x86_64/raw.csv) · [environment](windows-x86_64/environment.json) |

The two ARM64 runs were sequential. The [shared x86-64 runners](https://github.com/project-trames/bomalloc/actions/runs/51548980672)
used Rust 1.100.1. Both have only two logical CPUs. Four or more workers
oversubscribe them. Compare allocators within an environment. No CPU
affinity, frequency locking or scheduler isolation was applied.

## Throughput

Each cell counts **faster / within 5% / slower** for bomalloc. Divide
the peer's median time per operation by bomalloc's median. The middle
band includes 0.95 through 1.05. This is a descriptive threshold. Each
thread count contributes one entry. The 46 entries include 24 Rust
allocation tests, 10 ownership and thread tests, eight whole-program
Rust cases and four C API cases including SQLite. These correlated
workloads have different units and cannot predict a single speedup.

| Environment | vs mimalloc | vs jemalloc | vs System |
| --- | ---: | ---: | ---: |
| macOS ARM64 | 32 / 6 / 8 | 41 / 5 / 0 | 43 / 1 / 2 |
| Linux ARM64 | 22 / 7 / 17 | 36 / 9 / 1 | 40 / 2 / 4 |
| Linux x86-64 | 35 / 4 / 7 | 38 / 5 / 3 | 39 / 2 / 5 |
| Windows x86-64 | 7 / 3 / 36 | 11 / 0 / 35 | 30 / 2 / 14 |

Selected throughput ratios give **vs mimalloc / vs jemalloc**. Values
above 1 favor bomalloc. Each row uses the same unit across all peers.

| Workload | macOS ARM64 | Linux ARM64 | Linux x86-64 | Windows x86-64 |
| --- | ---: | ---: | ---: | ---: |
| Mixed 8 B to 64 KiB, 4 workers | 2.47 / 2.34 | 2.04 / 1.64 | 2.18 / 2.13 | 0.26 / 0.36 |
| Contiguous remote frees, 4 workers | 1.42 / 2.38 | 0.96 / 1.53 | 1.48 / 1.27 | 0.13 / 0.23 |
| Shuffled remote frees, 4 workers | 4.52 / 1.03 | 4.41 / 1.25 | 7.03 / 1.75 | 1.55 / 0.29 |
| Four producers to one consumer | 0.91 / 1.79 | 1.41 / 1.16 | 0.64 / 0.77 | 0.22 / 0.29 |
| Recursive Box tree, 1 worker | 0.71 / 2.16 | 0.70 / 2.09 | 1.16 / 1.41 | 0.12 / 0.35 |
| C mixed replacements | 1.20 / 1.32 | 1.13 / 1.00 | 1.35 / 1.20 | 0.26 / 0.32 |
| SQLite in memory | 0.97 / 1.00 | 0.90 / 0.99 | 1.17 / 0.98 | 0.96 / 1.10 |
| Random large requests, 4 workers | 0.93 / 6.74 | 0.64 / 16.51 | 0.71 / 30.83 | 0.78 / 16.59 |
| Repeated 17, 24 and 48 MiB requests | 3.74 / 10.82 | 0.73 / 11.83 | 1.11 / 16.24 | 10.54 / 18.68 |

Four-worker mixed allocation beat both peers in all eight rounds in
the three Unix environments. The result reversed in all eight Windows
rounds. On [one Windows runner in a separate diagnostic](https://github.com/project-trames/bomalloc/actions/runs/51551196800/job/159323425799)
a directly held lease took 4.52 ns per pair on MSVC and 4.58 ns on
MinGW. A Rust thread-local lease took 4.97 and 23.64 ns respectively.
The hosted heap took 6.59 and 24.00 ns. The MinGW assembly called
`TlsGetValue`. This diagnostic holds the machine fixed across both
compilers. It cannot substitute for a four-allocator MSVC comparison.

Shuffled free timing excludes allocation and final drain. With messages
and fan-in the queue and scheduling costs count too. Even with the Linux
mapping improvements, mimalloc still led the four-worker random large
case in all four environments.

## Tail latency

The two latency cases sample every 32nd mixed replacement. Values
below are **p99 / p99.9 in ns** for four workers, taking the median
of each process percentile. A zero at a low percentile can mean the
interval was shorter than one clock tick. All samples include clock reads.

| Environment | bomalloc | mimalloc | jemalloc | System |
| --- | ---: | ---: | ---: | ---: |
| macOS ARM64 | 62.5 / 271 | 209 / 792 | 166 / 458.5 | 750 / 1708.5 |
| Linux ARM64 | 84 / 813 | 250 / 645.5 | 167 / 583 | 167 / 792 |
| Linux x86-64 | 120 / 2023 | 241 / 751 | 411 / 3004 | 250 / 2589 |
| Windows x86-64 | 200 / 1500 | 200 / 1200 | 400 / 2300 | 950 / 3150 |

bomalloc's p99.9 exceeded mimalloc's on both Linux runs and Windows.
The lower p99 in three environments does not bound individual pauses.

## Retention

Seven cases track changes from the initial process baseline. The table
shows **RSS or working set growth in MiB after 200 ms idle**, before
explicit collection. Windows uses working set. Darwin can keep reusable
pages in RSS and has a separate physical footprint table.

| Workload | Environment | bomalloc | mimalloc | jemalloc | System |
| --- | --- | ---: | ---: | ---: | ---: |
| 64 MiB of 4 KiB objects, free all | macOS ARM64 | 7.44 | 69.12 | 65.95 | 64.67 |
| Same | Linux ARM64 | 6.37 | 70.01 | 65.13 | 64.25 |
| Same | Linux x86-64 | 6.37 | 70.54 | 66.14 | 0.12 |
| Same | Windows x86-64 | 7.47 | 68.81 | 68.56 | 1.06 |
| 256 MiB of large objects, free all | macOS ARM64 | 30.11 | 257.20 | 9.03 | 256.58 |
| Same | Linux ARM64 | 31.20 | 272.12 | 8.84 | 0.00 |
| Same | Linux x86-64 | 31.23 | 274.57 | 8.84 | 0.00 |
| Same | Windows x86-64 | 31.48 | 258.50 | 9.06 | 0.01 |

The hosted cache can retain one 31.5 MiB region after a large wave.
Explicit collection reduced bomalloc's large-wave delta to at most
0.04 MiB in these samples. Sparse live objects can keep whole segments
in use. In the Windows fragmented case, collection left 68.55 MiB for
bomalloc and 24.13 MiB for jemalloc. The [role-change experiment](../experiments/README.md)
also measures the cost of refilling an emptied cache after a pause.
These snapshots do not establish a long-running memory bound.
