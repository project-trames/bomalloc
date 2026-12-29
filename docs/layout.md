# Memory Layout & Runtime Policies

This document summarizes `bomalloc`'s internal size routing, segment geometry, thread-local caching modes, reclamation policy, and platform mapping behavior. For the synchronization invariants behind slice leases and directory shards, see [`ownership.md`](ownership.md).

## Segment Geometry & Size Routing

Each pooled segment is **2 MiB-aligned** and **2 MiB long**. Slice 0 stores segment headers, page bitmaps, and per-slice atomic return words, leaving **63 slices (32 KiB each)** or **504 logical 4 KiB pages** for payload allocations.

| Request | Storage |
| :--- | :--- |
| Size & alignment ≤ 4 KiB | 48 size classes, one 32 KiB slice per exclusive lease |
| 4,097–4,608 B, alignment ≤ 512 B | Seven 4,608-byte objects per 32 KiB slice |
| Remaining requests ≤ 1 MiB (size & alignment) | Contiguous 4 KiB logical pages (supports in-place growth) |
| Larger size or alignment (> 1 MiB) | Direct `SegmentSource` allocation with the original layout |

- Zero-size requests return `None`.
- A 4,609-byte allocation occupies two logical 4 KiB pages.
- Logical pages carry no implicit guarantee of physical contiguity or OS-level discard.
- Arena limits count all bytes requested from the `SegmentSource`, including idle pooled segments. Direct allocations must be freed explicitly, and all pointer lifetimes end no later than arena drop.

## C allocation ownership

The C ABI uses the same lease, bin, and mapping implementations as the
Rust global allocator. Each instance has a distinct static arena, source,
and TLS key. The C policy is a compile-time property of its source and
applies during reentrant calls and TLS teardown as well. Sharing a free
list across the two instances would violate the address rule below.

The C heap rounds a zero-size request up to one byte. Requests up to
128 KiB with alignment up to 4 KiB own a whole bin stride. Capacity may
exceed the requested length. C segments use the last 576 bytes of slice
zero for 512 page tags and 64 alignment hints. The Rust header layout and
Rust allocation addresses do not reserve any additional space.

- A newly assigned small slice gets the same bin tag on all eight pages.
  It skips fresh starts at page offset 16. Skipped starts retain physical
  bitmap positions and never produce a return bit. A 16-byte slice yields
  2,040 objects on the C heap and 2,048 on the Rust heap.
- A buffered run has 2–32 pages. Its first tag identifies the capacity
  and the second records the alignment. Successful in-place resizing
  changes only the first tag. A blocked extension falls back to allocation
  and copying without retrying the directory.
- All alignments represented by a small class divide its stride. A slice
  remembers the largest power-of-two alignment requested since assignment.
  A neighbor can therefore cause stronger alignment on a later resize.
  A reused page run can similarly retain a stronger hint. The caller's
  original guarantee always survives.
- Larger or more strongly aligned allocations use a private prefix.
  Ordinary large payloads start at page offset 16. Over-aligned direct
  mappings place the payload at an offset within the first slice of a
  segment-sized address interval. Both cases are recognized before
  dereferencing any segment metadata. An over-aligned pooled run carries
  prefix tags on its pages, including interior payload starts.

A live object pins its assignment. A new assignment writes the tags under
the directory guard before exposing the pointer. The owner synchronizes
handoff between threads. Tag loads and the shared alignment maximum use
relaxed atomics and never borrow the lease consumer's mutable state.
After moving a buffer, only the replacement pointer remains valid.
See the [public contract](../crates/bomalloc-ffi/README.md#ownership-and-capacity).

## Local Caching Modes

`bomalloc-core` provides three per-context handle configurations over a shared `Arena`:

1. **`Arena::local()`**: Minimal lease array; remote returns publish directly to target slice bitmap words.
2. **`Arena::local_batched()`**: Coalesces consecutive remote returns targeting the same 64-bit bitmap word (up to 16 blocks or 16 KiB) without touching object payloads.
3. **`Arena::local_buffered()` / `with_page_reserve()`** (hosted default): Adds bounded per-thread free lists opened lazily on first allocation (so pure consumers do not retain other threads' size-class caches).
   - Base capacity: up to **1,600 KiB** per thread across 49 small classes and ordinary page runs up to **128 KiB** (runs above 64 KiB pay for their first slot from the growth budget).
   - With `with_page_reserve()`, reused page lists can share an extra **2 MiB** per thread. Once a page list demonstrates reuse, small bins can borrow up to **256 KiB combined** from that reserve. The total stays at **3,648 KiB**. See the [capacity rules](ownership.md) and [paired measurements](../benchmarks/experiments/tail-c/followup/README.md).
   - Because cached objects pin their underlying slices/segments, call `flush()` before parking a thread for an extended period.

## Reclamation & Large-Run Cache

- **Cooperative collection**: `collect()` releases empty segments and advises whole idle slices inside pinned segments back to the OS (`MADV_FREE_REUSABLE`, `MADV_DONTNEED`, or `MEM_RESET`). It never steals another active thread's leases.
- **Automatic collection**: After sustained pooled frees without a refill, the hosted allocator may run collection during deallocation. When release tail latency is critical, disable this per thread via `GLOBAL.set_thread_automatic_collection(false)` or `bo_thread_set_automatic_collection(0)` (explicit arenas opt in with `Local::with_automatic_collection()`).
- **Hosted large-run cache (`1–16 MiB`)**: Requests above 1 MiB through 16 MiB (alignment ≤ 4 KiB) reuse runs inside up to eight lazy **31.5 MiB** regions. One region can remain mapped after the last large return until `GLOBAL.collect()`. `GLOBAL.reserved()` includes entire regions even when partially occupied.
- **Repeated `16–64 MiB` spare**: Repeated hosted requests above 16 MiB through 64 MiB (alignment ≤ 4 KiB) may hold one spare mapping (up to 64 MiB + 4 KiB prefix); the next ordinary backing request or `GLOBAL.collect()` drains it.
- **Exact quotas**: Explicit `Arena::new(OsSource, limit)` instances bypass the hosted large-run cache so backing charges remain exact.

## Linux Transparent Huge Pages (`linux-thp`)

On Linux hosts with 4 KiB pages, the default `linux-thp` feature can emit `MADV_HUGEPAGE` hints during sustained dense growth:

- For small-object segments, it checks measured residency of the preceding segment and leaves at least one segment unhinted after seven consecutive hints.
- For the large-run cache, it samples a 64 KiB boundary unit on growth: one dense observation permits a hint inside the next run, and two consecutive dense observations can extend it over the remaining unused prefix in that region.
- A workload shifting from dense to sparse writes can still see modest RSS overhead; see the [Linux mapping experiments](../benchmarks/experiments/mapping.md) and [lab notes](../benchmarks/lab.md#linux-mapping-density).
- Disable with `default-features = false` on `bomalloc` or `bomalloc-ffi`. Explicit `Arena<OsSource>` instances always use ordinary mappings.

## Page Storage & Locality Domains

- **`PageRun`**: `Arena::try_zeroed_pages(count, align)` (both arguments in 4 KiB page units) returns an owned [`PageRun`](../crates/bomalloc-core/src/run.rs) that dereferences to a byte slice, can be split at page boundaries, and releases each piece independently without writing free-list links into page payloads.
- **Logical locality domains**: A scheduler or application can hint a logical domain (such as a NUMA node or cache cluster) via `Local::set_locality`, `Arena::try_zeroed_pages_in`, `GLOBAL.set_thread_locality`, or `bo_thread_set_locality` (`-1` clears). Switching domains flushes the context; allocation prefers matching segments and custom `SegmentSource::acquire_segment` backing before falling back across domains. See [`ownership.md#placement`](ownership.md#placement).
