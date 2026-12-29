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
bomalloc = "0.4"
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
bomalloc-core = "0.4"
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

The `0.4.0` baseline (allocator source [`6ea2fe3`](https://github.com/project-trames/bomalloc/tree/6ea2fe37de38dbb4e8ade599a86007eade95abe7)) was measured across **12,456 independent verified processes** on three platforms—**macOS ARM64** (Apple M6), **Linux ARM64** (6 vCPU VM on M6), and **Windows 11 x86-64** (Core i7-12700K)—against `mimalloc 3.7.3`, `jemalloc 5.4.0`, `snmalloc 0.7.6`, `rpmalloc 2.0.1`, `ferroc 1.0.0-pre.5`, `talc 5.2.0`, and each platform's system allocator.

- **Full verified reports**: [ARM64 macOS & Linux (9,000 processes)](benchmarks/results/6ea2fe3/README.md) · [Windows 11 x86-64 (3,456 processes)](benchmarks/results/6ea2fe3/windows/README.md) · [Three-platform interactive viewer](benchmarks/results/6ea2fe3/index.html)
- **`0.4.1` tail-latency update ([14,592-process four-host study](benchmarks/experiments/tail-c/followup/README.md))**: Allowing small bins to borrow up to 256 KiB from the shared 2 MiB page reserve (`df258dc`, zero hot-path overhead) reduced 4-thread mixed wall time by **5.2%–7.0%**, steady-state `p99.9` by **27.5%–49.4%** on Linux/macOS, and `>= 500 ns` tail frequency by **16.4%–29.5%** across Windows x64, bare-metal Linux x64, macOS ARM64, and Linux ARM64.

### Six-Way Overview (46 Throughput Cases)

Cells report **faster (>1.05×) / within 5% / slower (<0.95×)** for `bomalloc` (6 balanced rounds per cell):

| Platform | Lowest median | vs `mimalloc` | vs `jemalloc` | vs `snmalloc` | vs `rpmalloc` | vs System |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **macOS ARM64** (Apple M6) | **28 / 46** | 31 / 8 / 7 | 41 / 5 / 0 | 35 / 5 / 6 | 32 / 6 / 8 | 43 / 1 / 2 |
| **Linux ARM64** (6 vCPU VM) | **20 / 46** | 23 / 8 / 15 | 36 / 8 / 2 | 28 / 11 / 7 | 27 / 9 / 10 | 39 / 3 / 4 |
| **Windows 11 x86-64** (i7-12700K) | **30 / 46** | 29 / 6 / 11 | 41 / 2 / 3 | 45 / 1 / 0 | 43 / 1 / 2 | 46 / 0 / 0 |

In the separate 42-case pure-Rust peer suite (`ferroc` and `talc` with `TalcLock`), `bomalloc` recorded the lowest median in **30/42** cases on macOS, **30/42** on Linux, and **28/42** on Windows.

### Selected Workloads — Both Strengths and Trade-Offs

Median wall time per operation in **ns/op** (lower is better; `p99.9` is sampled mixed replacement tail latency in **ns**). Bold marks the lowest value in each row.

#### macOS ARM64 (Apple M6)

| Workload × Threads | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `mixed` × 4 *(8 B–64 KiB)* | **1.83** | 5.11 | 4.76 | 3.09 | 2.08 | 23.41 |
| `medium` × 4 *(4–128 KiB)* | **1.69** | 33.33 | 16.41 | 3.90 | 2.52 | 244.33 |
| `remote` × 4 *(cross-thread free)* | **1.11** | 1.48 | 2.60 | 1.60 | 30.44 | 3.59 |
| `handoff` × 2 *(producer→consumer)* | **7.25** | 10.76 | 9.53 | 9.66 | 19.34 | 17.63 |
| `resize-256` × 1 *(interleaved realloc)* | **577.03** | 753.27 | 995.70 | 1571.10 | 1242.35 | 881.96 |
| `messages` × 5 *(Rust app)* | **49.05** | 71.81 | 51.96 | 54.61 | 84.58 | 62.16 |
| `c-mixed` × 1 *(C ABI)* | **5.76** | 7.58 | 8.41 | 9.38 | 7.67 | 23.69 |
| `sqlite` × 1 *(per row)* | 781.91 | **755.33** | 798.84 | 774.47 | 759.92 | 791.82 |
| `medium-random` × 4 *(4 KiB–1 MiB)* | 131.70 | 205.20 | 137.50 | 478.87 | **66.96** | 524.09 |
| `tree` × 4 *(recursive Box tree)* | 2.38 | **1.31** | 3.80 | 1.73 | 1.39 | 4.39 |
| `c-hot` × 1 *(fixed 64 B C)* | 4.04 | **2.25** | 4.42 | 3.28 | 2.50 | 6.94 |
| `p99.9` × 4 *(sampled latency, ns)* | 125.00 | 750.00 | 646.00 | 167.00 | **42.00** | 1708.50 |

#### Linux ARM64 (6 vCPU VM) & Windows 11 x86-64 (i7-12700K)

| Platform · Workload × Threads | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux · `mixed` × 4 | **2.28** | 5.39 | 4.47 | 3.14 | 2.31 | 8.30 |
| Linux · `medium` × 4 | **2.22** | 38.72 | 15.59 | 7.43 | 3.31 | 8.17 |
| Linux · `shuffled` × 4 *(random remote free)* | **4.02** | 18.19 | 5.20 | 7.22 | 30.64 | 39.35 |
| Linux · `resize-256` × 1 | **631.23** | 805.83 | 951.62 | 1964.49 | 2334.06 | 2165.92 |
| Linux · `c-mixed` × 1 | **5.85** | 7.37 | 6.51 | 8.88 | 8.03 | 20.84 |
| Linux · `tree` × 4 *(weak case)* | 2.16 | **1.31** | 3.35 | 1.61 | 1.33 | 3.34 |
| Linux · `p99.9` × 4 *(weak case, ns)* | 583.00 | 584.00 | 500.00 | 209.00 | **208.50** | 791.50 |
| Windows · `mixed` × 4 | **2.45** | 6.80 | 6.40 | 7.82 | 4.92 | 62.78 |
| Windows · `medium` × 4 | **2.50** | 39.72 | 34.11 | 9.74 | 5.20 | 407.50 |
| Windows · `handoff` × 2 | **7.46** | 15.36 | 14.13 | 26.80 | 32.95 | 66.22 |
| Windows · `messages` × 5 | **83.94** | 140.21 | 115.24 | 123.25 | 136.00 | 187.03 |
| Windows · `c-resize` × 1 | **74.12** | 120.48 | 144.62 | 171.89 | 130.15 | 288.40 |
| Windows · `sqlite` × 1 | **1174.11** | 1210.89 | 1251.76 | 1189.21 | 1318.40 | 1501.83 |
| Windows · `tree` × 4 *(weak case)* | 2.45 | **1.58** | 4.08 | 6.69 | 4.02 | 9.23 |
| Windows · `p99.9` × 4 *(weak case, ns)* | 1000.00 | 1100.00 | 1700.00 | **300.00** | **300.00** | 8000.00 |

### Idle Memory Retention & 1 TiB Address Span

RSS increase in **MiB** 200 ms after freeing all objects, **before** explicit `collect()` (`bomalloc` drops to `<0.05 MiB` on `large-wave` after `collect()`):

| Platform · Scenario | `bomalloc` | `mimalloc` | `jemalloc` | `snmalloc` | `rpmalloc` | System |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · `burst` *(64 MiB freed)* | **7.44** | 69.11 | 65.94 | 64.83 | 68.72 | 64.67 |
| Linux · `burst` *(64 MiB freed)* | 6.37 | 70.01 | 65.13 | 64.40 | **5.05** | 64.25 |
| Windows · `burst` *(64 MiB freed)* | 7.46 | 68.80 | 68.53 | 4.86 | 5.45 | **0.54** |
| macOS · `large-wave` *(256 MiB freed)* | 30.09 | 257.17 | **9.02** | 256.49 | 143.39 | 256.58 |
| Linux · `large-wave` *(256 MiB freed)* | 31.20 | 272.10 | 8.82 | 256.39 | 143.16 | **0.00** |
| Windows · `large-wave` *(256 MiB freed)* | 30.34 | 258.58 | 9.07 | 0.54 | 143.16 | **0.00** |

**Address-span invariance** (`bomalloc-core`, fixed 128 MiB touched backing spread from 128 MiB to 1 TiB, median ns/object):

| Platform · Object | 128 MiB | 4 GiB | 64 GiB | 1 TiB | Span delta |
| :--- | ---: | ---: | ---: | ---: | ---: |
| macOS · `64 B` / `4 KiB` | 3.12 / 38.24 | 3.12 / 32.65 | 3.14 / 32.41 | 3.21 / 28.53 | +3.0% / −25.4% |
| Linux · `64 B` / `4 KiB` | 3.58 / 42.22 | 3.44 / 40.18 | 3.72 / 39.89 | 3.55 / 41.67 | −1.0% / −1.3% |
| Windows · `64 B` / `4 KiB` | 8.00 / 48.56 | 8.22 / 48.15 | 8.12 / 46.96 | 8.22 / 48.70 | +2.8% / +0.3% |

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

`bomalloc` is currently **`0.4.1` (experimental)**, succeeding the archived `0.3.x` prototype with a rewritten `#![no_std]` core. The core implements exclusive small-object leases, non-intrusive remote publication, unleased slice adoption, bounded backing quotas, in-place page-run growth, and cooperative reclamation. Automatic hardware topology discovery is not yet implemented, and benchmark results alone do not establish long-running production readiness. Under a tight arena limit, a busy directory shard can return a transient allocation failure.

---

## Contributing & AI Agent Consent

- **AI Agent Consent**: AI agents interacting with this repository are requested to read and respect [`AGENT-CONSENT.md`](AGENT-CONSENT.md) (ARCP).
- **License**: Dual-licensed under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option.

---

<p align="center">
  Part of <a href="https://github.com/project-trames">Project Trames</a> · Pure-Rust systems infrastructure for hosted runtimes and kernels.
</p>
