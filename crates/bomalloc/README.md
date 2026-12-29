# bomalloc

[![Crates.io](https://img.shields.io/crates/v/bomalloc?style=flat-square&color=f06b45)](https://crates.io/crates/bomalloc)
[![docs.rs](https://img.shields.io/docsrs/bomalloc?style=flat-square&color=4c9aff)](https://docs.rs/bomalloc)
[![Rust 1.85+](https://img.shields.io/badge/Rust-1.85%2B-b65437?style=flat-square&logo=rust&logoColor=white)](https://github.com/project-trames/bomalloc)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-7c5269?style=flat-square)](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT)

**An ownership-aware concurrent memory allocator in pure Rust for macOS, Linux, and Windows.**

`bomalloc` provides a drop-in `#[global_allocator]` (`BoGlobalAllocator`) and explicit quota-bounded `Arena<OsSource>` heaps built on top of the zero-dependency `#![no_std]` [`bomalloc-core`](https://crates.io/crates/bomalloc-core) engine.

## Highlights

- **O(1) Address-Span-Invariant Lookup**: Pooled objects live in 2 MiB-aligned segments (`ptr & !(2 MiB - 1)`), keeping lookup cost constant across sparse address spans without trees, hash tables, or epoch reclamation.
- **Non-Intrusive Cross-Thread Returns**: Foreign frees publish bits into per-slice atomic masks in segment metadata via a single `Release` `fetch_or`—never touching object payloads or spinning on CAS loops—and are drained in batches by the owning thread.
- **Ownership-Aware Leases & Locality**: Exclusive 32 KiB slice leases keep local hot paths atomic-free while unleased slices can be adopted across threads without permanent arena pinning; optional logical locality domains support NUMA/cache-cluster placement hints.
- **Native OS Virtual-Memory Backends**: Darwin VM on macOS, anonymous `mmap` + adaptive Linux THP (`linux-thp`, enabled by default), and Windows `VirtualAlloc2` + PE static TLS on MinGW.
- **Explicit Quota-Bounded Arenas**: Create independent `Arena::new(OsSource, limit)` heaps with hard backing limits alongside the process-wide global allocator.

## Quick Start

Add `bomalloc` to your `Cargo.toml`:

```toml
[dependencies]
bomalloc = "0.5"
```

Register `BoGlobalAllocator` as your global allocator:

```rust
#[global_allocator]
static GLOBAL: bomalloc::BoGlobalAllocator = bomalloc::BoGlobalAllocator;

fn main() {
    let v = vec![7_u64; 32];
    assert_eq!(v[31], 7);
}
```

### Thread & Reclamation Controls

- Call `GLOBAL.flush()` before parking a thread for an extended period.
- Call `GLOBAL.collect()` under memory pressure to return empty segments and cached regions to the OS.
- Call `GLOBAL.set_thread_locality(Some(domain))` to prefer segments tagged with a logical domain on the current thread.
- Use `Arena::new(OsSource, limit)` for independent quota-bounded heaps.

### Feature Flags

- `linux-thp` *(enabled by default)*: Enables adaptive transparent huge-page (`MADV_HUGEPAGE`) hints on Linux. Disable with `default-features = false` if not desired.

## Related Crates

- [`bomalloc-core`](https://crates.io/crates/bomalloc-core): Zero-dependency `#![no_std]` core allocator for freestanding targets, kernels, and custom `SegmentSource` backends.
- [`bomalloc-ffi`](https://crates.io/crates/bomalloc-ffi): Named version 2 C ABI (`staticlib` / `cdylib`) with an independent heap and [`include/bomalloc.h`](https://github.com/project-trames/bomalloc/blob/main/include/bomalloc.h).

## Documentation & Benchmarks

For architecture diagrams, full cross-platform benchmark reports (macOS ARM64, Linux ARM64, Windows x86-64), and protocol design docs, see the main repository:

- [Repository README & Benchmarks](https://github.com/project-trames/bomalloc#readme)
- [Memory Layout & Policies](https://github.com/project-trames/bomalloc/blob/main/docs/layout.md)
- [Ownership & Reclamation Protocol](https://github.com/project-trames/bomalloc/blob/main/docs/ownership.md)
- [Segment Fill & Scaling](https://github.com/project-trames/bomalloc/blob/main/docs/scaling.md)

## Status

`bomalloc` `0.5.0` is **experimental**, succeeding the archived `0.3.x` prototype with a rewritten `#![no_std]` core. `0.5.0` isolates the C ABI heap and removes prefixes for buffered C allocations up to 128 KiB (alignment ≤ 4 KiB), building on `0.4.1`'s 256 KiB small-bin page-reserve borrowing.

## License

Dual-licensed under either the [MIT License](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT) or the [Apache License, Version 2.0](https://github.com/project-trames/bomalloc/blob/main/LICENSE-APACHE), at your option.
