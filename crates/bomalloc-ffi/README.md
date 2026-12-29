# bomalloc-ffi

[![Crates.io](https://img.shields.io/crates/v/bomalloc-ffi?style=flat-square&color=f06b45)](https://crates.io/crates/bomalloc-ffi)
[![docs.rs](https://img.shields.io/docsrs/bomalloc-ffi?style=flat-square&color=4c9aff)](https://docs.rs/bomalloc-ffi)
[![Rust 1.85+](https://img.shields.io/badge/Rust-1.85%2B-b65437?style=flat-square&logo=rust&logoColor=white)](https://github.com/project-trames/bomalloc)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-7c5269?style=flat-square)](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT)

**Version 2 C ABI (`staticlib` / `cdylib` / `rlib`) for [`bomalloc`](https://crates.io/crates/bomalloc).**

`bomalloc-ffi` exposes the `bo_*` allocation API declared in [`include/bomalloc.h`](https://github.com/project-trames/bomalloc/blob/main/include/bomalloc.h), with an independent heap and over-alignment support.

## Exported C API (ABI v2)

- Allocation: `bo_malloc`, `bo_calloc`, `bo_aligned_alloc`, `bo_posix_memalign`, `bo_realloc`, `bo_reallocarray`, `bo_free`, `bo_malloc_usable_size`
- Lifecycle & controls: `bo_allocator_abi_version`, `bo_allocator_initialize`, `bo_thread_set_automatic_collection`, `bo_thread_set_locality`, `bo_thread_flush`, `bo_collect`, `bo_reserved_bytes`

## Ownership and capacity

- Return each allocation to the same `bo_*` instance that issued it. Passing a pointer to another language or thread is fine. To transfer ownership, pass the matching destruction function too. Never release a C allocation with libc `free`, Rust `GlobalAlloc::dealloc` or a second copy of the library. Likewise, a Rust `Vec` must be destroyed by its Rust owner.
- `bo_malloc_usable_size` returns writable capacity. Track the logical length separately. For example, requesting 25 bytes may yield 32 writable bytes. A successful nonzero resize preserves the first `min(old_capacity, new_size)` bytes and the requested alignment. Failure leaves the original allocation intact. Resizing a live allocation to zero frees it.
- The C heap owns its segments, mapping cache, and per-thread buffers. `bo_collect`, `bo_reserved_bytes` and `bo_thread_*` affect only that instance. Applications using both heaps may retain a separate initial segment and cache on each side.
- Buffered allocations up to 128 KiB with alignment up to 4 KiB use segment metadata. Larger or more strongly aligned requests use private prefixes. The capacity and C-only statistics differ from earlier builds that returned the exact request size and shared state with a linked Rust allocator.

## Feature Flags

- `linux-thp` *(enabled by default)*: Forwards `bomalloc/linux-thp` for adaptive transparent huge-page hints on Linux.

## Building Native Libraries

From the repository checkout, use the packaging alias to build the `cdylib` and `staticlib` with `panic = "abort"`. A Rust panic terminates the host process. The override applies only to this command and its dependencies. Plain `cargo build --release` and downstream Rust projects keep their own profile settings.

```sh
cargo build-ffi
```

Prebuilt native libraries and [`bomalloc.h`](https://github.com/project-trames/bomalloc/blob/main/include/bomalloc.h) are also packaged via GitHub Actions in the [main repository](https://github.com/project-trames/bomalloc).

## License

Dual-licensed under either the [MIT License](https://github.com/project-trames/bomalloc/blob/main/LICENSE-MIT) or the [Apache License, Version 2.0](https://github.com/project-trames/bomalloc/blob/main/LICENSE-APACHE), at your option.
