<h1 align="center">bomalloc</h1>

<p align="center">
  <strong>An ownership-aware concurrent memory allocator in pure Rust for hosted runtimes and <code>#![no_std]</code> kernels.</strong>
</p>

<p align="center">
  Zero-dependency <code>#![no_std]</code> core · O(1) 2 MiB segment lookup · Non-intrusive atomic bitmap returns<br>
  Drop-in Rust <code>#[global_allocator]</code>, explicit quota-bounded arenas, and a versioned C ABI across macOS, Linux, and Windows.
</p>

<p align="center">
  <a href="https://crates.io/crates/bomalloc"><img src="https://img.shields.io/crates/v/bomalloc?style=flat-square&amp;color=f06b45" alt="Crates.io"></a>
  <a href="https://docs.rs/bomalloc"><img src="https://img.shields.io/docsrs/bomalloc?style=flat-square&amp;color=4c9aff" alt="docs.rs"></a>
  <a href="https://github.com/project-trames/bomalloc/releases/latest"><img src="https://img.shields.io/github/v/release/project-trames/bomalloc?style=flat-square&amp;color=f06b45" alt="Latest release"></a>
  <a href="https://github.com/project-trames/bomalloc/actions/workflows/core.yml"><img src="https://img.shields.io/github/actions/workflow/status/project-trames/bomalloc/core.yml?branch=main&amp;style=flat-square&amp;label=Core%20CI" alt="Core CI"></a>
  <a href="https://github.com/project-trames/bomalloc/actions/workflows/package.yml"><img src="https://img.shields.io/github/actions/workflow/status/project-trames/bomalloc/package.yml?branch=main&amp;style=flat-square&amp;label=Package%20CI" alt="Package CI"></a>
  <a href="Cargo.toml"><img src="https://img.shields.io/badge/Rust-1.85%2B%20%7C%20no__std-b65437?style=flat-square&amp;logo=rust&amp;logoColor=white" alt="Rust 1.85+ no_std"></a>
  <a href="LICENSE-MIT"><img src="https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-7c5269?style=flat-square" alt="MIT OR Apache-2.0"></a>
</p>

<p align="center">
  <a href="#highlights">Highlights</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#workspace-crates">Crates</a> ·
  <a href="#documentation">Docs</a>
</p>

---

## Highlights

- **Zero-Dependency `#![no_std]` Core**: [`bomalloc-core`](crates/bomalloc-core) runs without `std` or a bootstrap heap, links for freestanding `aarch64-unknown-none-softfloat` and `x86_64-unknown-none` targets, and isolates its atomic transitions in a Loom-verified [`protocol.rs`](crates/bomalloc-core/src/protocol.rs) module.
- **O(1) Address-Span-Invariant Lookup**: Pooled objects live in 2 MiB-aligned segments (`ptr & !(2 MiB - 1)`), keeping lookup cost constant from 128 MiB to 1 TiB sparse address spans without trees, hash tables, or epoch reclamation.
- **Non-Intrusive Cross-Thread Returns**: Foreign frees publish bits into per-slice atomic masks in segment metadata via a single `Release` `fetch_or`—never touching object payloads or spinning on CAS loops—and are drained in batches by the owning context.
- **Ownership-Aware Leases & Locality**: Exclusive 32 KiB slice leases keep local hot paths atomic-free while unleased slices can be adopted across threads without permanent arena pinning; optional locality domains support NUMA or cache-cluster placement with cross-domain fallback.
- **Page Runs & Hard Quotas**: Supports independent exact-quota `Arena<S>` instances, in-place page-run growth, and `PageRun` (`Arena::try_zeroed_pages`) for 4 KiB logical pages that split and release independently without writing free-list links into page payloads.
- **Hosted Rust & C ABI**: Provides [`bomalloc`](crates/bomalloc) (Darwin VM, anonymous Unix `mmap` + adaptive Linux THP, Windows `VirtualAlloc2` + PE static TLS on MinGW) and [`bomalloc-ffi`](crates/bomalloc-ffi) (`staticlib`/`cdylib` with [`include/bomalloc.h`](include/bomalloc.h)).

---

## Architecture

`bomalloc` separates its lock-free `#![no_std]` ownership core from OS virtual-memory backends and language bindings:

<p align="center">
  <img src="docs/assets/architecture.svg" alt="bomalloc architecture" width="900">
</p>

### Workspace Crates

| Crate | Target | Responsibility |
| :--- | :--- | :--- |
| [`bomalloc-core`](crates/bomalloc-core) | `#![no_std]` | 2 MiB segment allocator, slice leases, Loom-verified atomic return protocol, 4 KiB page runs, `CachedSource`, `PageRun`, and exact-quota `Arena<S>`. |
| [`bomalloc`](crates/bomalloc) | `std` (macOS, Linux, Windows) | `BoGlobalAllocator`, per-thread buffered locals, OS virtual-memory backends, adaptive Linux THP hints (`linux-thp`), and explicit `Arena<OsSource>`. |
| [`bomalloc-ffi`](crates/bomalloc-ffi) | C ABI (`staticlib` / `cdylib`) | Named v2 C allocation API ([`include/bomalloc.h`](include/bomalloc.h)) with an independent heap, size classes and over-alignment support. |

---

## Quick Start

### Hosted Rust (`#[global_allocator]`)

```toml
[dependencies]
bomalloc = "0.5"
```

```rust
#[global_allocator]
static GLOBAL: bomalloc::BoGlobalAllocator = bomalloc::BoGlobalAllocator;
```

- Call `GLOBAL.flush()` before parking a thread for an extended period, and `GLOBAL.collect()` under memory pressure.
- Use `Arena::new(OsSource, limit)` for independent quota-bounded heaps that bypass the hosted large-run cache.
- Use `default-features = false` on Linux if you want to disable the default `linux-thp` transparent huge-page hints.

### `#![no_std]` Core & Freestanding Verification

```toml
[dependencies]
bomalloc-core = "0.5"
```

```sh
cargo run --locked --example handoff
cargo test --locked

rustup target add aarch64-unknown-none-softfloat x86_64-unknown-none
checks/freestanding.sh
```

Supply a [`SegmentSource`](crates/bomalloc-core/src/arena.rs) for 2 MiB-aligned backing, share one `Arena` across workers, and keep one `Local` per execution context. See [`examples/handoff.rs`](crates/bomalloc-core/examples/handoff.rs) and [`tests/reuse.rs`](crates/bomalloc-core/tests/reuse.rs).

### C ABI (`bomalloc-ffi`)

Use the repository alias below to package the shared and static libraries with `panic = "abort"`. Ordinary Cargo builds keep their existing panic strategy.

```sh
cargo build-ffi
checks/abi.sh   # C ABI integration test on macOS or Linux
```

[`include/bomalloc.h`](include/bomalloc.h) defines the version 2 C API. The C heap has its own arena, mapping cache and thread-local state, even if the application uses Rust's `BoGlobalAllocator`. Keep each pointer with its originating allocator instance. See [C ownership and capacity](crates/bomalloc-ffi/README.md#ownership-and-capacity) for the buffer contract.

---

## Benchmarks

The latest evaluation (allocator source [`6855d41`](https://github.com/project-trames/bomalloc/commit/6855d410c818b681e0d70516a16f7655ade76549), **29,440 verified process records**) compares **eight allocators**—`bomalloc`, `mimalloc`, `jemalloc`, `snmalloc`, `rpmalloc`, `ferroc`, `talc`, and each platform's system allocator—across **five environments**: **macOS ARM64** (Apple M6), **Linux ARM64** (Lima VM on M6), **Windows 11 x86-64** (Core i7-12700K), **WSL2 Ubuntu x86-64** (Core i7-12700K), and **bare-metal Linux x86-64** (PVE, Celeron J4105).

- **Full verified reports**: [Five-platform report (29,440 processes)](benchmarks/results/c-pages-85e74f2/README.en.md) · [Per-workload tables](benchmarks/results/c-pages-85e74f2/tables.en.md) · [Method & reproduction](benchmarks/results/c-pages-85e74f2/method.en.md) · [Interactive viewer](benchmarks/results/c-pages-85e74f2/index.en.html)
- **Independent prefixless C heap (`6855d41` vs. `85e74f2`)**: Isolating the C heap and removing 16 B prefixes for buffered C allocations up to 128 KiB (alignment ≤ 4 KiB) reduced standalone shared-library 64 B alloc/touch/free time by **6.0%–30.8%** (callback `c-hot`: **−11.9% to −33.8%** across all five platforms, 8/8 paired wins each) and made `c-mixed` fastest on **all five platforms** (with macOS `c-mixed` +5.9% slower than the previous `bomalloc` build; packaging with `cargo build-ffi` `panic = "abort"` saves a further **9.4%–24.6%** on standalone 64 B dynamic-library calls).
- **256 KiB page-reserve borrowing (`0.4.1`)**: Kept enabled—reduced 4-thread `mixed` wall time by **6.0%–6.6%** and 4-thread `p99.9` tail latency by **5.7%–17.0%** across all five platforms with ≤ ±0.07 MiB idle memory delta.

### Eight-Way Overview (50 Throughput Cases)

All 46 common throughput cases include all eight allocators; the 4 C ABI and SQLite cases include the six allocators with C adapters. Cells report **faster (>1.05×) / within 5% / slower (<0.95×)** for `bomalloc` (8 balanced rounds per cell):

| Platform | Lowest median *(46 common / 50 total)* | vs `mimalloc` | vs `jemalloc` | vs `snmalloc` | vs `rpmalloc` | vs `ferroc` | vs `talc` | vs System |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **macOS ARM64** (Apple M6) | **28** / **29** | 37 / 6 / 7 | 45 / 3 / 2 | 37 / 8 / 5 | 35 / 6 / 9 | 33 / 6 / 7 | 41 / 1 / 4 | 46 / 2 / 2 |
| **Linux ARM64** (Lima · M6) | **20** / **21** | 27 / 7 / 16 | 38 / 11 / 1 | 32 / 11 / 7 | 31 / 7 / 12 | 32 / 6 / 8 | 41 / 1 / 4 | 44 / 2 / 4 |
| **Windows 11 x86-64** (i7-12700K) | **16** / **18** | 30 / 4 / 16 | 39 / 6 / 5 | 26 / 10 / 14 | 26 / 6 / 18 | 28 / 4 / 14 | 42 / 1 / 3 | 50 / 0 / 0 |
| **WSL2 Ubuntu** (i7-12700K) | **23** / **24** | 33 / 7 / 10 | 39 / 7 / 4 | 30 / 13 / 7 | 31 / 7 / 12 | 32 / 6 / 8 | 41 / 1 / 4 | 44 / 1 / 5 |
| **Bare-metal Linux** (PVE · J4105) | **20** / **21** | 33 / 3 / 14 | 42 / 4 / 4 | 31 / 4 / 15 | 33 / 7 / 10 | 31 / 2 / 13 | 42 / 0 / 4 | 43 / 3 / 4 |

`bomalloc` recorded the most lowest-median wins among all eight allocators on every tested platform. On macOS, pure Rust builds without FFI stayed within −0.3% to +1.4% across 9 repeated workloads (4-thread `p99.9` unchanged at 42 ns); Windows showed scheduling/layout sensitivity on `bulk × 4` in standalone pure-Rust repeats and remains under investigation.

### Selected Workloads — Both Strengths and Trade-Offs

Median wall time per operation in **ns/op** (lower is better; `p99.9` is sampled 4-thread mixed replacement tail latency in **ns**). Bold marks the lowest value among the listed peers in each row (full 8-way numbers in [`tables.en.md`](benchmarks/results/c-pages-85e74f2/tables.en.md)).

#### macOS ARM64 (Apple M6)

| Workload × Threads | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | `ferroc` | `talc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mixed` × 4 *(8 B–64 KiB)* | **1.52** | 4.84 | 4.33 | 2.62 | 1.83 | 3.00 | 154.01 | 23.76 |
| `medium` × 4 *(4–128 KiB)* | **1.52** | 33.50 | 13.79 | 3.31 | 2.11 | 3.16 | 126.28 | 251.34 |
| `remote` × 4 *(cross-thread free)* | **0.94** | 1.32 | 2.51 | 1.47 | 29.47 | 1.08 | 32.63 | 3.00 |
| `handoff` × 2 *(producer→consumer)* | **6.83** | 9.59 | 8.99 | 7.09 | 25.25 | 17.13 | 130.13 | 21.16 |
| `resize-256` × 1 *(interleaved realloc)* | **423.36** | 659.56 | 865.14 | 1316.19 | 1043.60 | 1294.63 | 439.44 | 809.27 |
| `messages` × 5 *(Rust app)* | **48.91** | 72.30 | 51.66 | 57.37 | 96.22 | 111.95 | 227.07 | 64.24 |
| `c-mixed` × 1 *(C ABI)* | **4.99** | 6.73 | 7.18 | 8.26 | 6.81 | — | — | 21.81 |
| `sqlite` × 1 *(per row)* | 678.76 | 677.44 | 688.91 | **675.42** | 678.07 | — | — | 702.32 |
| `medium-random` × 4 *(4 KiB–1 MiB)* | 117.18 | 191.50 | 133.27 | 448.12 | **60.13** | 693.99 | 219.93 | 537.32 |
| `tree` × 4 *(recursive Box tree)* | 2.05 | **1.21** | 3.47 | 1.57 | 1.27 | 1.33 | 93.14 | 3.94 |
| `c-hot` × 1 *(fixed 64 B C)* | 3.01 | 2.13 | 3.86 | 2.79 | **2.11** | — | — | 6.08 |
| `p99.9` × 4 *(sampled latency, ns)* | 83.00 | 708.00 | 375.00 | 125.00 | **42.00** | 83.00 | 28583.00 | 1750.00 |

#### Linux ARM64, Windows 11 x86-64, WSL2 & Bare-Metal Linux

| Platform · Workload × Threads | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | `ferroc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Lima ARM64 · `mixed` × 4 | **1.84** | 5.24 | 4.02 | 2.56 | 2.04 | 2.93 | 7.40 |
| Lima ARM64 · `medium` × 4 | **1.98** | 39.36 | 13.50 | 4.81 | 2.46 | 2.60 | 7.21 |
| Lima ARM64 · `shuffled` × 4 | **4.38** | 16.79 | 5.47 | 6.28 | 31.49 | 6.77 | 45.22 |
| Lima ARM64 · `c-mixed` × 1 | **5.24** | 6.73 | 5.64 | 7.86 | 6.74 | — | 18.39 |
| Lima ARM64 · `c-hot` × 1 *(weak case)* | 2.74 | **1.90** | 2.17 | 2.07 | 1.93 | — | 4.51 |
| Lima ARM64 · `p99.9` × 4 *(weak case, ns)* | 417.00 | 625.00 | 458.50 | 167.00 | **125.00** | 375.00 | 666.50 |
| Windows · `mixed` × 4 | 2.52 | 6.73 | 6.46 | 3.09 | **2.31** | 4.34 | 62.36 |
| Windows · `messages` × 5 | **85.51** | 138.38 | 115.78 | 104.48 | 112.53 | 144.76 | 188.09 |
| Windows · `c-mixed` × 1 | **6.55** | 9.14 | 12.66 | 10.33 | 9.44 | — | 30.78 |
| Windows · `c-resize` × 1 | **104.97** | 150.24 | 172.56 | 112.31 | 123.22 | — | 296.55 |
| Windows · `c-hot` × 1 *(weak case)* | 4.60 | 3.04 | 4.44 | 3.20 | **2.95** | — | 23.53 |
| Windows · `p99.9` × 4 *(weak case, ns)* | 950.00 | 1100.00 | 1700.00 | 200.00 | **150.00** | 800.00 | 7950.00 |
| WSL2 · `mixed` × 4 | **2.19** | 8.07 | 6.17 | 2.99 | 2.77 | 3.60 | 10.80 |
| WSL2 · `remote` × 4 | **1.48** | 3.77 | 3.59 | 4.00 | 26.34 | 4.12 | 29.44 |
| WSL2 · `c-mixed` × 1 | **7.51** | 9.71 | 11.73 | 10.78 | 9.85 | — | 28.10 |
| WSL2 · `p99.9` × 4 *(weak case, ns)* | 897.00 | 607.00 | 1724.00 | 269.00 | **148.50** | 863.00 | 2029.00 |
| PVE J4105 · `mixed` × 4 | **13.28** | 36.41 | 28.96 | 18.36 | 18.92 | 17.59 | 38.63 |
| PVE J4105 · `medium` × 4 | **10.79** | 185.17 | 138.52 | 49.18 | 14.53 | 15.43 | 38.97 |
| PVE J4105 · `c-mixed` × 1 | **39.29** | 45.16 | 54.36 | 50.05 | 45.86 | — | 92.31 |
| PVE J4105 · `p99.9` × 4 *(weak case, ns)* | 5907.00 | 2318.50 | 10295.50 | 1272.50 | **768.00** | 5910.00 | 8053.00 |

### Idle Memory Retention & 1 TiB Address Span

RSS increase (working set on Windows) in **MiB** 200 ms after freeing all objects, **before** explicit `collect()` (`bomalloc` drops to `≤ 0.06 MiB` on `large-wave` after `collect()`):

| Platform · Scenario | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · `burst` *(64 MiB freed)* | **7.44** | 69.11 | 65.92 | 64.83 | 68.72 | 64.67 |
| Lima ARM64 · `burst` *(64 MiB freed)* | 6.37 | 70.01 | 65.13 | 64.40 | **5.05** | 64.25 |
| Windows · `burst` *(64 MiB freed)* | 7.46 | 68.80 | 68.53 | 4.84 | 5.43 | **0.93** |
| WSL2 · `burst` *(64 MiB freed)* | 6.37 | 70.04 | 66.17 | 64.34 | **4.99** | 64.25 |
| PVE J4105 · `burst` *(64 MiB freed)* | 6.49 | 70.07 | 66.20 | 64.39 | **5.11** | 64.25 |
| macOS · `large-wave` *(256 MiB freed)* | 30.09 | 257.19 | **9.03** | 256.50 | 143.39 | 256.58 |
| Lima ARM64 · `large-wave` *(256 MiB freed)* | 31.20 | 272.10 | 8.82 | 256.39 | 143.16 | **0.00** |
| Windows · `large-wave` *(256 MiB freed)* | 30.34 | 258.58 | 9.07 | 0.53 | 143.13 | **0.00** |
| WSL2 · `large-wave` *(256 MiB freed)* | 31.15 | 274.04 | 8.86 | 256.39 | 143.11 | **0.00** |
| PVE J4105 · `large-wave` *(256 MiB freed)* | 31.20 | 272.10 | 8.89 | 256.12 | 143.12 | **0.06** |

**Address-span invariance** (`bomalloc-core`, fixed 128 MiB touched backing spread from 128 MiB to 1 TiB, median free + refill `cycle ns` per object):

| Platform · Object | 128 MiB | 4 GiB | 64 GiB | 1 TiB | Span delta |
| :--- | ---: | ---: | ---: | ---: | ---: |
| macOS · `64 B` / `4 KiB` | 2.87 / 26.95 | 2.85 / 25.03 | 2.86 / 25.41 | 2.85 / 25.10 | −0.9% / −6.8% |
| Lima ARM64 · `64 B` / `4 KiB` | 3.10 / 34.04 | 3.11 / 33.89 | 3.11 / 34.70 | 3.12 / 33.81 | +0.4% / −0.7% |
| Windows · `64 B` / `4 KiB` | 7.40 / 45.20 | 7.46 / 46.31 | 7.39 / 45.75 | 7.38 / 45.49 | −0.3% / +0.6% |
| WSL2 · `64 B` / `4 KiB` | 8.49 / 56.63 | 8.55 / 54.08 | 8.38 / 54.69 | 8.68 / 54.58 | +2.2% / −3.6% |
| PVE J4105 · `64 B` / `4 KiB` | 28.39 / 348.00 | 27.90 / 349.77 | 27.95 / 351.66 | 27.68 / 349.62 | −2.5% / +0.5% |

> **Downstream workload**: As an optional real-world testbed, the [Trames hosted memory trial](benchmarks/trames/README.md) also evaluates allocators under `trames-memory` (sparse address spaces, anonymous remapping, COW fork, and cross-thread teardown).

---

## Documentation

| Document | Contents |
| :--- | :--- |
| [Memory Layout & Policies](docs/layout.md) | Size routing table, local caching modes, collection & large-run caches, adaptive Linux THP, `PageRun`, and locality domains. |
| [Ownership & Reclamation Protocol](docs/ownership.md) | Segment directory, single-visitor exclusion, non-intrusive return masks, placement, and retention policies (read before implementing `SegmentSource`). |
| [Segment Fill & Scaling](docs/scaling.md) | Working-set scaling, full-chain suffix skipping, and contiguous page-run search diagnostics. |
| [Benchmark Suite & Experiments](benchmarks/README.md) | Workload definitions, [mechanism lab](benchmarks/experiments/README.md), and `--verify-source` reproduction commands. |

---

## Status

`bomalloc` is currently **`0.5.0` (experimental)**, succeeding the archived `0.3.x` prototype with a rewritten `#![no_std]` core. `0.5.0` isolates the C ABI heap (`bomalloc-ffi`) and removes 16 B allocation prefixes for buffered C requests up to 128 KiB (alignment ≤ 4 KiB) while retaining `0.4.1`'s 256 KiB page-reserve borrowing, exclusive small-object leases, non-intrusive remote publication, unleased slice adoption, bounded backing quotas, in-place page-run growth, and cooperative reclamation. Automatic hardware topology discovery is not yet implemented, and benchmark results alone do not establish long-running production readiness. Under a tight arena limit, a busy directory shard can return a transient allocation failure.

---

## Contributing & AI Agent Consent

- **AI Agent Consent**: AI agents interacting with this repository are requested to read and respect [`AGENT-CONSENT.md`](AGENT-CONSENT.md) (ARCP).
- **License**: Dual-licensed under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option.

---

<p align="center">
  Part of <a href="https://github.com/project-trames">Project Trames</a> · Pure-Rust systems infrastructure for hosted runtimes and kernels.
</p>
