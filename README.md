<h1 align="center">bomalloc</h1>

<p align="center">
  <strong>An ownership-aware concurrent memory allocator in pure Rust for hosted runtimes and <code>#![no_std]</code> kernels.</strong>
</p>

<p align="center">
  Zero-dependency <code>#![no_std]</code> core · O(1) 2 MiB segment lookup · Non-intrusive atomic bitmap returns<br>
  Drop-in Rust <code>#[global_allocator]</code>, explicit quota-bounded arenas, and a versioned C ABI across macOS, Linux, and Windows.
</p>

<p align="center">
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
  <a href="#memory-layout--policies">Layout &amp; Policies</a> ·
  <a href="#workspace-crates">Crates</a> ·
  <a href="#documentation">Docs</a>
</p>

---

## Highlights

- **Zero-Dependency `#![no_std]` Core**: [`bomalloc-core`](crates/bomalloc-core) runs without `std` or a bootstrap heap, links cleanly for freestanding `aarch64-unknown-none-softfloat` and `x86_64-unknown-none` targets, and isolates its atomic transitions in a Loom-verified [`protocol`](crates/bomalloc-core/src/protocol.rs) module.
- **O(1) Address-Span-Invariant Lookup**: Pooled objects live in 2 MiB-aligned segments (`ptr & !(2 MiB - 1)`), keeping lookup cost constant from 128 MiB to 1 TiB sparse address spans without trees, hash tables, or epoch reclamation.
- **Non-Intrusive Cross-Thread Returns**: Foreign frees publish bits into per-slice atomic return masks in segment metadata via a single `Release` `fetch_or`—never touching object payloads or spinning on CAS loops—and are drained in batches by the owning context.
- **Ownership-Aware Territory & Locality**: Exclusive small-object leases (32 KiB slices) keep local hot paths atomic-free while unleased slices can be adopted across threads without permanent arena pinning; optional logical locality tags support NUMA or cache-cluster placement with cross-domain fallback.
- **Page-Run & Quota Primitives**: Includes exact-quota independent `Arena<S>` instances, in-place page-run growth, and `PageRun` (`Arena::try_zeroed_pages`) for 4 KiB logical pages that split and release independently without writing free-list links into page payloads.
- **Hosted Rust & C ABI**: Provides [`bomalloc`](crates/bomalloc) (`#[global_allocator]` backed by Darwin VM, anonymous Unix `mmap`, or Windows `VirtualAlloc2` + native PE TLS on MinGW) and [`bomalloc-ffi`](crates/bomalloc-ffi) (`staticlib`/`cdylib` with [`include/bomalloc.h`](include/bomalloc.h)).

---

## Architecture

`bomalloc` separates the lock-free ownership core from OS virtual-memory backends and language bindings:

```text
┌─────────────────────────────────────────────────────────────────────────┐
│             Hosted Rust (#[global_allocator])  ·  C ABI (FFI)           │
│     bomalloc (BoGlobalAllocator, OS sources)  ·  bomalloc-ffi (v2)      │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ SegmentSource · Local / Arena
┌────────────────────────────────────┴────────────────────────────────────┐
│                       bomalloc-core (#![no_std])                        │
│  ┌─────────────────────┐  ┌─────────────────────┐  ┌─────────────────┐  │
│  │  2 MiB Segments     │  │  32 KiB Slice Leases│  │ Sharded Segment │  │
│  │  Slice 0 Metadata   │  │  Local LIFO +       │  │ Directory       │  │
│  │  4 KiB Page Bitmaps │  │  Atomic Return Bits │  │ (Single-Visitor)│  │
│  └─────────────────────┘  └─────────────────────┘  └─────────────────┘  │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │ 2 MiB Aligned Backing & Advice
┌────────────────────────────────────┴────────────────────────────────────┐
│                        Pluggable Backing Sources                        │
│  Darwin VM (macOS)  ·  Unix mmap / THP (Linux)  ·  VirtualAlloc2 (Win)  │
│              Custom Kernel / Physical Memory Pool (no_std)              │
└─────────────────────────────────────────────────────────────────────────┘
```

### Workspace Crates

| Crate | Target | Responsibility |
| :--- | :--- | :--- |
| [`bomalloc-core`](crates/bomalloc-core) | `#![no_std]` | 2 MiB segment allocator, slice leases, atomic return protocol, contiguous 4 KiB page runs, `CachedSource`, `PageRun`, and exact-quota `Arena<S>`. |
| [`bomalloc`](crates/bomalloc) | `std` (macOS, Linux, Windows) | `BoGlobalAllocator`, per-thread buffered locals, OS virtual-memory backends, adaptive Linux THP hints (`linux-thp`), and explicit `Arena<OsSource>`. |
| [`bomalloc-ffi`](crates/bomalloc-ffi) | C ABI (`staticlib` / `cdylib`) | Prefixed v2 C allocation API ([`include/bomalloc.h`](include/bomalloc.h)) with private size/alignment prefixes and over-alignment support. |

---

## Quick Start

### Hosted Rust (`#[global_allocator]`)

```rust
#[global_allocator]
static GLOBAL: bomalloc::BoGlobalAllocator = bomalloc::BoGlobalAllocator;
```

- Call `GLOBAL.flush()` before parking a thread for an extended period to release thread-local caches and pending remote batches.
- Call `GLOBAL.collect()` under memory pressure to release empty segments and advise idle slices back to the OS.
- Use `Arena::new(OsSource, limit)` for independent quota-bounded heaps that bypass the hosted large-run cache for exact backing accounting.
- Disable the default `linux-thp` feature with `default-features = false` if you prefer ordinary Linux mappings without transparent huge-page hints.

### `#![no_std]` Core & Custom Backing

```sh
# Run the cross-context handoff example and test suite
cargo run --locked --example handoff
cargo test --locked

# Verify freestanding ARM64 and x86-64 linking without a global allocator
rustup target add aarch64-unknown-none-softfloat x86_64-unknown-none
checks/freestanding.sh
```

Implement [`SegmentSource`](crates/bomalloc-core/src/arena.rs) to supply 2 MiB-aligned backing, share one `Arena` across workers, and keep one `Local` per execution context (flushing before parking; dropping relinquishes all leases). See [`examples/handoff.rs`](crates/bomalloc-core/examples/handoff.rs) and [`tests/reuse.rs`](crates/bomalloc-core/tests/reuse.rs) for reference usage.

### C ABI (`bomalloc-ffi`)

```sh
cargo build --release -p bomalloc-ffi
checks/abi.sh   # C ABI integration test on macOS or Linux
```

[`include/bomalloc.h`](include/bomalloc.h) defines the prefixed version 2 C API. C allocations store size and alignment in a private prefix; do not mix C API allocations with libc `free` or Rust `GlobalAlloc::dealloc`.

---

## Benchmarks

The `0.1.0` candidate ([`6ea2fe3`](https://github.com/project-trames/bomalloc/tree/6ea2fe37de38dbb4e8ade599a86007eade95abe7)) was evaluated across **12,456 independent verified processes** on three platforms—macOS ARM64 (Apple M6), Linux ARM64 (6 vCPU VM on M6), and Windows 11 x86-64 (Core i7-12700K)—comparing `bomalloc` against `mimalloc 3.7.3`, `jemalloc 5.4.0`, `snmalloc 0.7.6`, `rpmalloc 2.0.1`, `ferroc 1.0.0-pre.5`, `talc 5.2.0`, and each platform's system allocator.

- **Full reports**: [ARM64 macOS & Linux report (9,000 processes)](benchmarks/results/6ea2fe3/README.md) · [Windows 11 x86-64 report (3,456 processes)](benchmarks/results/6ea2fe3/windows/README.md) · [Three-platform offline interactive viewer](benchmarks/results/6ea2fe3/index.html)
- **Additional studies**: [Four-platform historical matrix](benchmarks/results/README.md) · [Mechanism & scaling experiments](benchmarks/experiments/README.md) · [Reproduction guide](benchmarks/README.md)

### Six-Way Throughput Summary (46 Cases)

Each cell lists **faster (>1.05×) / within 5% / slower (<0.95×)** for `bomalloc` based on six balanced rounds of median wall time per operation:

| Platform | Lowest median (of 46) | vs `mimalloc` | vs `jemalloc` | vs `snmalloc` | vs `rpmalloc` | vs System |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **macOS ARM64** (Apple M6) | **28 / 46** | 31 / 8 / 7 | 41 / 5 / 0 | 35 / 5 / 6 | 32 / 6 / 8 | 43 / 1 / 2 |
| **Linux ARM64** (6 vCPU VM) | **20 / 46** | 23 / 8 / 15 | 36 / 8 / 2 | 28 / 11 / 7 | 27 / 9 / 10 | 39 / 3 / 4 |
| **Windows 11 x86-64** (i7-12700K) | **30 / 46** | 29 / 6 / 11 | 41 / 2 / 3 | 45 / 1 / 0 | 43 / 1 / 2 | 46 / 0 / 0 |

In the separate 42-case pure-Rust peer comparison (`ferroc` and `talc` with `TalcLock`), `bomalloc` achieved the lowest median in **30/42** cases on macOS, **30/42** on Linux, and **28/42** on Windows.

### Selected Highlights & Honest Trade-Offs

- **Mixed & medium workloads**: Lowest median across all 12 platform × thread-count combinations (`1/2/4/8` workers) for mixed `8 B–64 KiB` allocation (`2.37–2.79×` `mimalloc` at 4 threads), and lowest across all three platforms for interleaved 256-object resize (`resize-256`, `+23%` to `+31%` over second place).
- **Address-span invariance (128 MiB → 1 TiB)**: Holding 128 MiB of touched backing constant while expanding segment spans to 1 TiB changed median `64 B` and `4 KiB` allocation time by at most ~3% across macOS, Linux, and Windows ([details](benchmarks/results/6ea2fe3/README.md#大地址范围与映射)).
- **Idle memory retention**: After releasing a 64 MiB burst and waiting 200 ms without explicit collection, `bomalloc` retained `6.4–7.4 MiB` RSS vs `65–70 MiB` for `mimalloc` and `jemalloc`; after a 256 MiB large wave it retained `~30–31 MiB` (`<0.05 MiB` after `collect()`), vs `256–272 MiB` for `mimalloc` and `snmalloc`.
- **Known trade-offs**: Single-size recursive `Box` trees (`tree`) and fixed-size `c-hot` favor `mimalloc`; uncached random medium allocations (`medium-random`) favor `rpmalloc`; sampled 4-worker `p99.9` latency on Linux (`583 ns`) and Windows (`1000 ns`) trails `rpmalloc` and `snmalloc` (`208–300 ns`). Workloads sensitive to those patterns should benchmark directly.

### Downstream Evaluation

- **Runtime memory workload**: As one downstream testbed, the optional [Trames hosted memory trial](benchmarks/trames/README.md) benchmarks allocators under `trames-memory` (sparse address spaces, anonymous remapping, COW fork, and cross-thread child teardown).

---

## Memory Layout & Policies

### Size Routing

| Request | Storage |
| :--- | :--- |
| Size & alignment ≤ 4 KiB | 48 size classes, one 32 KiB slice per exclusive lease |
| 4,097–4,608 B, alignment ≤ 512 B | 7 × 4,608 B objects per 32 KiB slice |
| Remaining requests ≤ 1 MiB (size & alignment) | Contiguous 4 KiB logical pages (supports in-place growth) |
| Larger size or alignment (> 1 MiB) | Direct `SegmentSource` allocation with original layout |

Zero-size requests return `None`. Each pooled segment is 2 MiB-aligned and 2 MiB long; Slice 0 stores segment and slice metadata, leaving **63 slices (504 logical 4 KiB pages)** for allocations. Logical pages carry no implicit guarantee of physical contiguity or OS-level discard.

### Caching, Collection & Placement

- **Local caching modes**:
  - `Arena::local()`: Minimal lease array; remote returns publish immediately.
  - `Arena::local_batched()`: Coalesces remote returns targeting the same 64-bit bitmap word (up to 16 blocks or 16 KiB) without touching payloads.
  - `Arena::local_buffered()` / `with_page_reserve()` (hosted default): Adds bounded per-thread free lists opened on first allocation (base 1,600 KiB across size classes and page runs up to 128 KiB, plus up to 2 MiB shared reserve for repeatedly drained page lists; [refill experiment](benchmarks/experiments/refill/README.md)).
- **Reclamation & large-run cache**: `collect()` advises whole idle slices inside pinned segments without stealing active leases. Automatic collection during sustained frees can be disabled per thread via `GLOBAL.set_thread_automatic_collection(false)` or `bo_thread_set_automatic_collection(0)`. Hosted `1–16 MiB` requests (alignment ≤ 4 KiB) reuse up to eight lazy 31.5 MiB regions (retaining at most one idle region until `collect()`), and repeated `16–64 MiB` requests may retain one spare mapping until the next ordinary backing request or `collect()`. Explicit `Arena::new(OsSource, limit)` bypasses this cache for exact quota enforcement.
- **Linux transparent huge pages (`linux-thp`)**: On 4 KiB-page Linux hosts, the hosted allocator gates `MADV_HUGEPAGE` hints on measured residency of preceding segments/boundary units so sparse writes avoid RSS inflation ([Linux mapping measurements](benchmarks/experiments/mapping.md)).
- **Page storage & locality domains**: `Arena::try_zeroed_pages(count, align)` returns an owned [`PageRun`](crates/bomalloc-core/src/run.rs) that can split at 4 KiB page boundaries and release pieces independently. Callers or schedulers can tag logical placement domains with `Local::set_locality`, `Arena::try_zeroed_pages_in`, `GLOBAL.set_thread_locality`, or `bo_thread_set_locality`; switching domains flushes the context, and allocation falls back across domains if the preferred domain is full ([placement policy](docs/ownership.md#placement)).

---

## Documentation

- [Ownership & Reclamation Protocol](docs/ownership.md) — Segment directory, single-visitor exclusion, non-intrusive return masks, placement, and retention policies (read before implementing a custom `SegmentSource`).
- [Segment Fill & Scaling Diagnostics](docs/scaling.md) — Working-set scaling, full-chain suffix skipping, and page-run search benchmarks.
- [Benchmark Suite & Methodology](benchmarks/README.md) · [Lab Experiments](benchmarks/lab.md) — Workload definitions, statistical methodology, and `--verify-source` reproduction commands.

---

## Status

`bomalloc` is currently at **`0.1.0` (experimental)**. The core implements exclusive small-object leases, non-intrusive remote publication, unleased slice adoption, bounded backing quotas, in-place page-run growth, and cooperative reclamation. Automatic hardware topology discovery is not yet implemented, and benchmark results alone do not establish long-running production readiness. Note that under a tight arena limit, a busy directory shard can still return a transient allocation failure.

---

## Contributing & AI Agent Consent

- **AI Agent Consent**: AI agents interacting with this repository are requested to read and respect [`AGENT-CONSENT.md`](AGENT-CONSENT.md) (ARCP).
- **License**: Dual-licensed under either the [MIT License](LICENSE-MIT) or the [Apache License, Version 2.0](LICENSE-APACHE), at your option.

---

<p align="center">
  Part of <a href="https://github.com/project-trames">Project Trames</a> · Pure-Rust systems infrastructure for hosted runtimes and kernels.
</p>
