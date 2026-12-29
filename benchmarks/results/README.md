# Allocator comparisons

[2026-12-29 · Independent C heap & eight allocators on five platforms (EN)](c-pages-85e74f2/README.en.md) · [Results by workload (EN)](c-pages-85e74f2/tables.en.md) · [Offline viewer (EN)](c-pages-85e74f2/index.en.html) · [中文版](c-pages-85e74f2/README.md)

[2026-12-29 · Previous 0.4.1 eight-allocator baseline (ZH)](5434244/README.md) · [Offline viewer](5434244/index.html) · [Results by workload](5434244/tables.md)

## 2026-12-24

[Offline chart in Chinese](index.html) · [Every ratio and paired win](tables.md) · [Workload definitions](../README.md) · [Address spans](../experiments/address.md) · [Linux page policies](../experiments/mapping.md)

The [six-way ARM64 comparison](six.md) adds snmalloc and rpmalloc in
separate balanced recordings. See the [paired results](extended.md) or
select a platform marked 六家对照 in the chart.

Open `index.html` from a checkout to change the platform, comparison
allocator and workload. The viewer embeds the medians, including the
separate large-address trials. It needs no web server.

## What we ran

[Source 88e4c18](https://github.com/project-trames/bomalloc/tree/88e4c18b9c2d484c1a538cf89ac67054b66a0c01)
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
| [Linux x86-64](linux-x86_64/README.md) | Intel Xeon Platinum 8573C, 2 vCPUs | 4 KiB | [CSV](linux-x86_64/raw.csv) · [environment](linux-x86_64/environment.json) |
| [Windows x86-64](windows-x86_64/README.md) | AMD EPYC 9V74, 2 vCPUs, MinGW | 4 KiB | [CSV](windows-x86_64/raw.csv) · [environment](windows-x86_64/environment.json) |

The two ARM64 runs were sequential. The [shared x86-64 runners](https://github.com/project-trames/bomalloc/actions/runs/51553589450)
used Rust 1.100.1. Both have only two logical CPUs. Four or more workers
oversubscribe them. Compare allocators within an environment. No CPU
affinity, frequency locking or scheduler isolation was applied.

On the [first macOS pass](darwin-first-arm64/README.md) the median relative
MAD across the 184 throughput cells was 16.32%. We repeated the entire
suite with the same executables after host load fell. The repeat measured
1.25%. The table above and all results below use this second pass.
The initial 1,760 samples remain [separately available](darwin-first-arm64/raw.csv)
in addition to the 7,040 primary samples. The viewer includes both.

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
| macOS ARM64 | 34 / 5 / 7 | 41 / 3 / 2 | 43 / 1 / 2 |
| Linux ARM64 | 22 / 9 / 15 | 36 / 8 / 2 | 39 / 2 / 5 |
| Linux x86-64 | 39 / 4 / 3 | 34 / 6 / 6 | 38 / 2 / 6 |
| Windows x86-64 | 22 / 8 / 16 | 45 / 1 / 0 | 46 / 0 / 0 |

Selected throughput ratios give **vs mimalloc / vs jemalloc**. Values
above 1 favor bomalloc. Each row uses the same unit across all peers.

| Workload | macOS ARM64 | Linux ARM64 | Linux x86-64 | Windows x86-64 |
| --- | ---: | ---: | ---: | ---: |
| Mixed 8 B to 64 KiB, 4 workers | 2.58 / 2.35 | 2.18 / 1.68 | 2.73 / 2.23 | 1.65 / 2.38 |
| Contiguous remote frees, 4 workers | 1.45 / 2.74 | 1.03 / 1.80 | 1.57 / 1.33 | 0.73 / 1.24 |
| Shuffled remote frees, 4 workers | 3.57 / 0.93 | 3.85 / 1.25 | 3.97 / 1.03 | 7.88 / 1.74 |
| Four producers to one consumer | 1.51 / 2.08 | 2.09 / 1.53 | 0.79 / 0.85 | 0.48 / 1.20 |
| Recursive Box tree, 1 worker | 0.77 / 2.32 | 0.75 / 2.07 | 1.13 / 1.53 | 0.63 / 1.86 |
| C mixed replacements | 1.27 / 1.37 | 1.19 / 1.00 | 1.87 / 1.28 | 1.01 / 1.37 |
| SQLite in memory | 0.98 / 1.02 | 0.93 / 1.00 | 1.18 / 1.01 | 1.02 / 1.07 |
| Random large requests, 4 workers | 0.95 / 6.96 | 0.65 / 16.38 | 1.21 / 20.86 | 0.93 / 20.39 |
| Repeated 17, 24 and 48 MiB requests | 3.53 / 11.32 | 0.74 / 12.07 | 1.73 / 13.42 | 9.92 / 18.29 |

Four-worker mixed allocation beat both peers in all eight rounds on all
four machines. Single-worker Box trees still favored mimalloc in three
environments. The C mixed test improved relative to the [earlier
comparison](https://github.com/project-trames/bomalloc/tree/cc80cdef06bacf530bfeccf44bcbc1b54cd25e26/benchmarks/results)
on ARM64. SQLite was close on macOS, while mimalloc led on Linux ARM64.

The [previous Windows measurement](https://github.com/project-trames/bomalloc/blob/ff662cd99fc3b6defe09a614c735a4bd92f5ec5c/benchmarks/results/windows-x86_64/README.md)
had 36 losses to mimalloc and a 40.86 ns hot loop. This run had 16 losses
and a 4.77 ns hot loop. The CPU changed from EPYC 9V45 to 9V74 between
jobs. The [separate cache test](../experiments/README.md#windows-的线程缓存)
holds the machine fixed across paths and compilers. On MinGW the current
hosted heap took 5.10 ns per pair, a directly held lease took 4.68 ns,
and the plain Rust thread-local lease took 51.50 ns. The corresponding
MSVC values were 6.12, 4.51 and 4.57 ns. The full four-allocator
comparison uses MinGW throughout.

Shuffled free timing excludes allocation and final drain. With messages
and fan-in the queue and scheduling costs count too. The four-worker
random large case favored bomalloc over mimalloc on the Xeon runner
and mimalloc on Linux ARM64. Both runners benefited from the
[density-based Linux mapping policy](../experiments/mapping.md).

## Tail latency

The two latency cases sample every 32nd mixed replacement. Values
below are **p99 / p99.9 in ns** for four workers, taking the median
of each process percentile. A zero at a low percentile can mean the
interval was shorter than one clock tick. All samples include clock reads.

| Environment | bomalloc | mimalloc | jemalloc | System |
| --- | ---: | ---: | ---: | ---: |
| macOS ARM64 | 42 / 271 | 209 / 708.5 | 125 / 375 | 791 / 1667 |
| Linux ARM64 | 84 / 750 | 250 / 583.5 | 125 / 437.5 | 145.5 / 667 |
| Linux x86-64 | 178.5 / 2146 | 346.5 / 1145 | 577.5 / 3805.5 | 342 / 2596.5 |
| Windows x86-64 | 100 / 1700 | 300 / 1250 | 400 / 3050 | 1200 / 4150 |

bomalloc's p99.9 exceeded mimalloc's on both Linux runs and Windows.
The lower p99 on all four machines does not bound individual pauses.

## Retention

Seven cases track changes from the initial process baseline. The table
shows **RSS or working set growth in MiB after 200 ms idle**, before
explicit collection. Windows uses working set. Darwin can keep reusable
pages in RSS and has a separate physical footprint table.

| Workload | Environment | bomalloc | mimalloc | jemalloc | System |
| --- | --- | ---: | ---: | ---: | ---: |
| 64 MiB of 4 KiB objects, free all | macOS ARM64 | 7.44 | 69.13 | 65.94 | 64.67 |
| Same | Linux ARM64 | 6.37 | 70.01 | 65.13 | 64.25 |
| Same | Linux x86-64 | 6.42 | 70.60 | 66.27 | 0.12 |
| Same | Windows x86-64 | 7.48 | 68.83 | 68.56 | 0.82 |
| 256 MiB of large objects, free all | macOS ARM64 | 30.11 | 257.20 | 9.03 | 256.58 |
| Same | Linux ARM64 | 31.20 | 272.12 | 8.84 | 0.00 |
| Same | Linux x86-64 | 31.26 | 274.58 | 8.83 | 0.00 |
| Same | Windows x86-64 | 31.48 | 258.58 | 9.04 | 0.01 |

The hosted cache can retain one 31.5 MiB region after a large wave.
Explicit collection reduced bomalloc's large-wave delta to at most
0.05 MiB in these samples. Sparse live objects can keep whole segments
in use. In the Windows fragmented case, collection left 68.55 MiB for
bomalloc and 24.13 MiB for jemalloc. The [role-change experiment](../experiments/README.md)
also measures the cost of refilling an emptied cache after a pause.
These snapshots do not establish a long-running memory bound.
