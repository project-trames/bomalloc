# Independent C Heap Five-Platform Evaluation

2026-12-29 · [中文原版](README.md) · [Per-workload tables](tables.en.md) · [Offline viewer](index.en.html) · [Method & reproduction](method.en.md) · [Summary CSV](summary.csv)

**Recommendation: keep the independent C heap.** Common fixed-size allocations and frees are faster on all five platforms. Under the same packaging policy, standalone shared-library alloc/touch/free time for 64 B objects dropped by **6.0% to 30.8%**. Mixed-size requests are faster on four platforms and **5.9% slower** on macOS. If only one follow-up item is pursued next, prioritize the 1,024-live-slot mixed workload on macOS, where all 12 standalone client pairs moved in the same direction.

[Revision `6855d41`](https://github.com/project-trames/bomalloc/commit/6855d410c818b681e0d70516a16f7655ade76549) and the [baseline `85e74f2`](https://github.com/project-trames/bomalloc/tree/85e74f2cea6d333002e10ad7b9b17f6c3c809fb8) use the same 256 KiB page-reserve borrowing cap. C and Rust share the core implementation while owning separate heaps and thread-local caches. C requests up to 128 KiB with alignment up to 4 KiB resolve usable capacity via per-page markers inside segment headers; larger or more strongly aligned requests retain private prefixes. Callers track logical lengths separately and must return every pointer to its originating allocation API and library instance. When both heaps are active concurrently, each retains its own caches and segments; see [Memory Layout & Runtime Policies](../../../docs/layout.md).

## Eight Allocators Across 46 Common Throughput Cases

Each case ranks allocators by median time per operation (lower is better). The table counts how many cases each allocator finished with the lowest median (ties allowed). Two tail-latency cases and seven memory cases also include all eight allocators. Because `ferroc` and `talc` lack equivalent C adapters, the four C API and SQLite cases are reported separately.

| Environment | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | System | ferroc | talc |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · M6 | **28** | 5 | 1 | 1 | 2 | 0 | 5 | 4 |
| Linux ARM64 · Lima | **20** | 10 | 2 | 0 | 6 | 0 | 6 | 2 |
| Windows · i7 | **16** | 7 | 3 | 2 | 10 | 0 | 6 | 2 |
| Linux · WSL2 | **23** | 4 | 1 | 0 | 8 | 0 | 7 | 3 |
| Bare-metal Linux · J4105 | **20** | 8 | 0 | 6 | 5 | 0 | 5 | 2 |

`bomalloc` won the most lowest-median cases on every platform. Margins vary by workload, so win counts do not translate into a single application speedup. Four-thread mixed `p99.9` tail latency still shows a clear gap against `rpmalloc` (e.g. `5,907 ns` vs. `768 ns` on PVE). Main-table tail latency comes from the Rust mixed workload and does not establish C tail latency.

## C Allocation Timing Deltas

Each cell is the median per-round paired percentage change (negative is faster). The left two columns run the [standalone C client](../../experiments/tail-c/probes/client.c) linked against shared libraries built with `cargo build-ffi` (12 pairs each). The right three columns come from the callback driver (8 pairs each). Both groups use `panic = "abort"`. [Standalone client CSV](clients.csv) · [Callback & other paired deltas](paired.csv)

| Environment | Shared lib 64 B | Shared lib mixed | Callback 64 B | Callback mixed | Callback resize |
| --- | ---: | ---: | ---: | ---: | ---: |
| macOS | −12.6% | +5.9% | −11.9% | +6.2% | −4.0% |
| Lima | −12.7% | −3.4% | −13.1% | +4.4% | −4.9% |
| Windows | −30.8% | −14.6% | −32.0% | −15.1% | +3.5% |
| WSL2 | −8.0% | −7.5% | −33.8% | −8.5% | +3.8% |
| PVE | −6.0% | −21.8% | −13.7% | −19.7% | +5.3% |

- **Mixed C requests (`c-mixed`)** finished fastest among all six C-capable allocators on **all five platforms** (e.g. `4.99 ns/op` on macOS vs. `6.73 ns/op` for fastest peer `mimalloc`), even with the +5.9% regression relative to the previous `bomalloc` build on macOS. On Lima, the callback and shared-library mixed results moved in opposite directions, underscoring the need to measure the real linking mode.
- **Fixed sizes** (16 B, 64 B, and 256 B) were faster in all 12/12 standalone client pairs on every platform. Main-table 64 B callbacks still trail the fastest peer (e.g. `4.60 ns/op` on Windows vs. `2.95 ns/op` for `rpmalloc`).
- **Repeated resize (`c-resize`)** improved on both ARM64 hosts and slowed on all three x86-64 hosts (+3.8% on Windows and +3.4% on WSL2 in 32-pair extended repeats). On SQLite, at least one peer remains faster on every platform; no before/after SQLite pairing was run in this round.
- **Packaging policy**: Comparing `cargo build-ffi` (`panic = "abort"`) against default `unwind` on the same new revision reduced standalone 64 B shared-library time by **9.4% to 24.6%**. The [packaging workflow](../../../.github/workflows/package.yml) uses the [Cargo alias](../../../.cargo/config.toml), scoped only to the FFI artifacts and dependencies built by that command.

## Rust Path & Extended Repeats

The [32-pair extended repeats](repeat.csv) run 4× the workload of the main table. On macOS, a standalone Rust-only build without FFI stayed within **−0.3% to +1.4%** across 9 throughput cases, with 4-thread `p99.9` unchanged at `42 ns`. In the combined main benchmark workspace containing both APIs, macOS 1/2/4/8-thread `mixed` changed by +2.3%, +2.9%, +2.6%, and +0.3%, respectively. Compilation and link layout affect timings, so these results do not guarantee zero regression across arbitrary Rust applications.

**Two Windows risks remain.** In the combined workspace, 4-thread `small-random` slowed by 7.2% across 32 pairs and by 13.9% (27/32 slower) when pinned to P-cores; in the standalone Rust-only build without FFI, those deltas were −1.8% and +2.3%. Conversely, 4-thread `bulk` slowed by 16.2% and 21.9% in the standalone Rust-only binary under both scheduling modes, while measuring +1.8% and −2.8% in the combined benchmark binary. Because dependency graphs, link sets, and code layouts differ, these measurements cannot isolate the root cause; future work should investigate `bulk × 4` inside one fixed Windows build before modifying the Rust fast path.

## Memory, Address Spans & Correctness

- Rust still packs 2,048 × 16 B objects per 32 KiB slice; the C heap reserves address space for prefix discrimination and packs 2,040 per slice. Each C segment uses 576 B inside the reserved header slice for page markers. Main-table memory measurements cover Rust workloads and do not quantify peak RSS when both heaps remain concurrently hot.
- Expanding the address span from 128 MiB to 1 TiB over a fixed 128 MiB active working set changed 64 B free+refill cycle time from `2.87` to `2.85 ns` on macOS and from `28.39` to `27.68 ns` on PVE. On Lima and PVE, 16 GiB and 64 GiB contiguous requests recorded 72 OS rejections each across plain mappings, System, and `bomalloc`; all rejections are preserved and only successful runs are timed.
- macOS release tests passed 90 tests, and Miri passed 74 test runs. The core passes strict provenance checks; host address-to-pointer recovery still emits Miri warnings, limiting coverage there. Windows, WSL2, Linux ARM64, and macOS all passed cross-thread stress tests (8,388,608 slot operations each covering migration, resize, usable capacity, and reclamation). Additional C checks are in [portable.sh](portable.sh), [validate.cmd](validate.cmd), and [abi.c](../../../checks/abi.c).
- Standalone shared and static C libraries passed link checks. `bomalloc-core` checks under Rust 1.88, while host thread-cache const initialization hits E0080 (also present on earlier commits). All benchmarks used `nightly-2026-10-16`.

This archive contains **29,440 process records**: 23,200 primary records, 480 standalone C client runs, 3,072 extended repeats, 1,920 pure-Rust controls, and 768 Windows P-core repeats. An initial Windows pass overlapped with background compiler lookups and was discarded in full and rerun. See [method.en.md](method.en.md) for full reproduction and audit steps.
