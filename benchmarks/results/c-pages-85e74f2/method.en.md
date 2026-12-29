# Independent C Heap Benchmark Method & Reproduction

[Report (EN)](README.en.md) · [Per-workload tables](tables.en.md) · [中文原版](method.md) · [Offline viewer](index.en.html)

## Scope

Within each platform, we compare [baseline `85e74f2`](https://github.com/project-trames/bomalloc/tree/85e74f2cea6d333002e10ad7b9b17f6c3c809fb8) and the [independent C heap `6855d41`](https://github.com/project-trames/bomalloc/commit/6855d410c818b681e0d70516a16f7655ade76549) using identical drivers, lockfiles, compiler (`nightly-2026-10-16`), and 256 KiB page-reserve borrowing cap. Subsequent commit [`7a92075`](https://github.com/project-trames/bomalloc/commit/7a92075200c7e7398da956c7407413cc9a12600c) only updated how the stress test joins worker threads. Every sample runs in a fresh process under default OS scheduling; host and virtualized runs on the same physical machine ran sequentially.

| Environment | CPU | Logical CPUs | Primary | Shared-lib clients | Extended repeats | Pure Rust |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [macOS 27.0.1](mac/environment.json) | Apple M6 | 12 | [4,592](mac/samples.jsonl) | [96](mac/clients.jsonl) | [768](mac/repeat.jsonl) | [640](mac/rust.jsonl) |
| [Lima Linux ARM64](lima/environment.json) | Same M6 | 6 | [4,736](lima/samples.jsonl) | [96](lima/clients.jsonl) | [768](lima/repeat.jsonl) | — |
| [Windows 11 GNU](windows/environment.json) | i7-12700K | 20 | [4,400](windows/samples.jsonl) | [96](windows/clients.jsonl) | [768](windows/repeat.jsonl) | [640](windows/rust.jsonl) |
| [Ubuntu 24.04 WSL2](wsl/environment.json) | Same i7-12700K | 20 | [4,736](wsl/samples.jsonl) | [96](wsl/clients.jsonl) | [768](wsl/repeat.jsonl) | — |
| [PVE Bare-Metal Linux](pve/environment.json) | Celeron J4105 | 4 | [4,736](pve/samples.jsonl) | [96](pve/clients.jsonl) | — | — |

The first ~524 records of the initial Windows run overlapped with background compiler lookup processes; that entire run was discarded and all 4,400 records were rerun without cherry-picking. Standalone client and extended repeat runs occurred between the two primary runs with identical binary digests. PVE executed the exact Linux x86-64 binaries compiled on WSL2. Background activity, frequency scaling, and hybrid-core scheduling can still introduce variance.

On Windows, the same binaries were also rerun for [768 extended repeats](windows-p/repeat.jsonl) and [640 pure-Rust controls](windows-p/rust.jsonl) constrained via [physical.py](physical.py) to one logical CPU per each of the 8 P-cores (using [EfficiencyClass / CoreIndex](windows-p/mask.json)). Those results are labeled `windows-p` and `windows-p-rust` in `repeat.csv` and excluded from primary rankings.

## Metrics & Statistical Protocol

- The [primary driver](../5434244/matrix.py) runs seed `5434244`, scale `4`, shuffling cases per round and rotating allocator positions. All eight allocators run 46 throughput, 2 latency, and 7 memory cases (8 rounds each); six allocators additionally run the 4 [C callback & SQLite](../../src/bin/c-api.rs) throughput cases (6 rounds each), totaling 3,664 ranking/resource records per host.
- Peers: `mimalloc 3.7.3`, `tikv-jemallocator 0.8.0`, `snmalloc 0.7.6`, `rpmalloc 2.0.1`, System, `ferroc 8044048c`, and `talc 5.2.0` (`TalcLock` + `RawSpinlock` + `GlobalAllocSource<System>`). Only one `bomalloc` result enters the ranking.
- Throughput is total process wall time divided by total operations (`ns/op`), taking the median across rounds. Tail latency samples every 32nd mixed replacement, computes per-process quantiles across merged threads, and reports the cross-process median. Memory reports RSS (working set on Windows) delta vs. startup; `idle` waits 200 ms. See [workload definitions](../../README.md).
- Paired deltas (`cache` = 24 cases × 8 pairs; `ffi` = 4 cases × 8 pairs comparing `abort` vs. `unwind` on the new build) alternate execution order and report the median of `(new / old - 1)` in [paired.csv](paired.csv).
- The [standalone C client](../../experiments/tail-c/probes/client.c) tests both revisions built with `cargo build-ffi` via [clients.py](clients.py) (seed `122903`, 12 alternating pairs; 8M ops per fixed size, 4,194,304 ops for mixed across 1,024 live slots requesting 16–8,192 B with first/last byte verification).
- [Extended repeats](repeat.py) use seed `122904`, scale `16`, 12 cases × 32 alternating pairs. On macOS and Windows, [rust_only.py](rust_only.py) builds only the two `bomalloc` revisions inside the isolated `rust-peers` workspace without `ffi` across 10 Rust cases.
- [Address-span tests](../../experiments/span.py) run 12 rounds per case (`spread` varies span over a 128 MiB working set; `wide` tests contiguous allocation with 128 touched offsets, capped at 256 MiB on Windows; Linux additionally compares plain `mmap` vs. `MAP_NORESERVE`).

## Offline Audit

From the repository root (Python 3.9+ with assertions enabled):

```sh
cd benchmarks/results/c-pages-85e74f2
python3 -B rebuild.py
```

[rebuild.py](rebuild.py) reuses [audit.py](../5434244/audit.py) and [publish.py](../5434244/publish.py) to verify file SHA-256 digests, schedules, round counts, work counts, checksums, quantiles, address statuses, and PVE/WSL2 binary parity.

## Reproduction

For the exact shell/batch commands to rebuild both revisions in an isolated temporary directory and rerun every platform suite, see the command blocks in [method.md](method.md#重跑).
