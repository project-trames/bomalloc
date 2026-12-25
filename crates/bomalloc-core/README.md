# bomalloc-core

[![Crates.io](https://img.shields.io/crates/v/bomalloc-core?style=flat-square&color=f06b45)](https://crates.io/crates/bomalloc-core)
[![docs.rs](https://img.shields.io/docsrs/bomalloc-core?style=flat-square&color=4c9aff)](https://docs.rs/bomalloc-core)
[![Rust 1.85+ no_std](https://img.shields.io/badge/Rust-1.85%2B%20%7C%20no__std-b65437?style=flat-square&logo=rust&logoColor=white)](https://github.com/project-trames/bomalloc)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-7c5269?style=flat-square)](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT)

**Zero-dependency `#![no_std]` ownership-aware allocator core without a bootstrap heap.**

`bomalloc-core` allocates from caller-supplied 2 MiB-aligned segments (`SegmentSource`), links for freestanding targets such as `aarch64-unknown-none-softfloat` and `x86_64-unknown-none`, and isolates its atomic state transitions in a Loom-verified protocol module.

## Highlights

- **No `std`, No Bootstrap Heap**: All metadata lives inside slice zero of each 2 MiB segment.
- **O(1) Segment Lookup**: Constant-time pointer-to-segment resolution (`ptr & !(2 MiB - 1)`) regardless of sparse address span.
- **Non-Intrusive Cross-Thread Returns**: Remote frees set atomic bitmap bits in segment metadata via a single `Release` `fetch_or` without touching object payloads or spinning on CAS loops.
- **Exclusive 32 KiB Slice Leases**: Local hot paths are atomic-free; unleased slices can be adopted by other execution contexts without permanent pinning.
- **4 KiB Page Runs & Hard Quotas**: Exact-quota `Arena<S>` instances, in-place page-run growth, and `PageRun` (`Arena::try_zeroed_pages`) that split and release independently without writing free-list links into page payloads.

## Quick Start

Add `bomalloc-core` to your `Cargo.toml`:

```toml
[dependencies]
bomalloc-core = "0.4"
```

Implement [`SegmentSource`](https://docs.rs/bomalloc-core/latest/bomalloc_core/trait.SegmentSource.html) to provide 2 MiB-aligned backing memory (`SEGMENT_SIZE`), share one `Arena` across execution contexts, and keep one `Local` or `BufferedLocal` per context.

For a complete runnable example, see [`examples/handoff.rs`](https://github.com/project-trames/bomalloc/blob/main/crates/bomalloc-core/examples/handoff.rs).

If you are on macOS, Linux, or Windows and want a ready-to-use `#[global_allocator]` with OS virtual-memory backends, use [`bomalloc`](https://crates.io/crates/bomalloc) instead.

## Documentation

- [Main Repository & Benchmarks](https://github.com/project-trames/bomalloc#readme)
- [Ownership & Reclamation Protocol](https://github.com/project-trames/bomalloc/blob/main/docs/ownership.md) *(read before implementing `SegmentSource`)*
- [Memory Layout & Policies](https://github.com/project-trames/bomalloc/blob/main/docs/layout.md)
- [Segment Fill & Scaling](https://github.com/project-trames/bomalloc/blob/main/docs/scaling.md)

## License

Dual-licensed under either the [MIT License](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT) or the [Apache License, Version 2.0](https://github.com/project-trames/bomalloc/blob/main/LICENSE-APACHE), at your option.
