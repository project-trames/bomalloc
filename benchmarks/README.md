# Allocator comparisons

The [C heap comparison](results/c-pages-85e74f2/README.md) runs eight
allocators on five platforms. It includes separate C and SQLite results,
paired library builds, and a [self-contained viewer](results/c-pages-85e74f2/index.html).

See the [Windows 11 x86-64 report](results/6ea2fe3/windows/README.md) for 3,456 additional measurements on a Core i7-12700K.

This separate workspace compares bomalloc, mimalloc 3.7.3, tikv-jemallocator
0.8.0 (jemalloc 5.4.0 plus the revision in Cargo.lock) and the system
allocator. The comparison tools and their native libraries are excluded
from the allocator's dependency graph.

See the [6ea2fe3 ARM64 report](results/6ea2fe3/README.md) for the six-allocator and Rust comparisons, resize, address span and Linux THP experiments ([offline viewer](results/6ea2fe3/index.html)).

See the [four-platform comparison](results/README.md) for 7,040 samples,
including the [full ratio tables](results/tables.md) and [offline viewer](results/index.html).
Open the HTML file from your local checkout. The separate
[six-allocator tables](results/extended.md) add snmalloc and rpmalloc
on macOS and Linux ARM64. Select a platform marked 六家对照 in the viewer.
The [extended results](results/six.md) explain the differences.
The separate [Rust comparison](rust-peers/README.md) runs the same Rust
workloads with bomalloc, ferroc and talc. It has its own nightly workspace
and lockfile.

The [mechanism experiments](experiments/README.md) cover C layouts, ownership
transfer, automatic collection, role changes and mapping reuse. They also
include [address spans through 1 TiB and contiguous allocations](experiments/address.md)
and [Linux huge-page policy](experiments/mapping.md). See the [method](lab.md)
for all three. Counter builds never provide performance measurements.

The optional [Trames memory trial](trames/README.md) runs seven more
configurations with a pinned local runtime checkout. It has its own
lockfile, results and source digest.

## Reproduce

Use an otherwise idle machine, Rust 1.88 or later, a C toolchain, make,
and Python 3.9 or later. macOS and glibc Linux use the default host
toolchains. The Windows job uses native Python, Rust for
`x86_64-pc-windows-gnu` and MinGW GCC. See the workflow for build paths.

```sh
python3 benchmarks/run.py target/six --extended --rounds 6 --scale 4
python3 benchmarks/run.py target/trial --rounds 8 --scale 4
python3 benchmarks/run.py target/trial --report-only
python3 benchmarks/run.py target/growth --cases resize resize-8 resize-64 resize-256 regrow
python3 benchmarks/run.py target/focus --cases hot mixed fanout sqlite pinned
python3 -B benchmarks/test_runner.py
python3 -B benchmarks/summary.py --check
python3 -B benchmarks/experiments/check.py
cargo run --locked --release -p bomalloc --example cache_access
```

### Optional six-way comparison

Use `--extended` with a C++20 compiler, curl and tar. The runner fetches the
[snmalloc 0.7.6](https://github.com/microsoft/snmalloc/releases/tag/0.7.6)
and [rpmalloc 2.0.1](https://github.com/mjansson/rpmalloc/releases/tag/2.0.1)
source archives from codeload, checks pinned SHA-256 digests before
extraction and builds the upstream code with the same release profile.
For offline use, put the codeload archives in `benchmarks/target/archives/`
as `snmalloc-0.7.6.tar.gz` and `rpmalloc-2.0.1.tar.gz` (or under
`$BOMALLOC_BENCH_TARGET/archives`). The default four-way build needs
neither archive. Six rounds give one full rotation. The same `--cases`
and `--report-only` options work with either matrix.

snmalloc uses its upstream sized Rust shim and separately prefixed C
symbols. rpmalloc uses its named API with overrides disabled, native lazy
initialization and thread-exit callbacks. Ordinary Rust requests up to
16-byte alignment use rpmalloc's normal path. Larger alignments use the
aligned API. Every application binary installs one global allocator.
The memory trim step calls snmalloc's `cleanup_unused()` on returned
allocators. rpmalloc's `rpmalloc_thread_collect()` is empty in this release.
Use the pre-trim full, freed and idle samples to compare retention.

### Report checks

Use `python3 -B benchmarks/summary.py --check` to audit the archived
reports. For exact six-way source verification run the same command
with `--verify-extended` at [the six-way results revision](https://github.com/project-trames/bomalloc/tree/b7aa7858d103857a24b18a98d97be5d5f5dce378).
The [earlier six-way report](https://github.com/project-trames/bomalloc/blob/9c4a3bd7874eedd8822b65896be0c7bc9240a193/benchmarks/results/six.md)
predates the hosted page reserve. Use the [paired experiment](experiments/refill/README.md)
to measure its effect alongside the hosted fallback changes.
The original four-way recordings have their own source revision.

The summary command audits the two six-way CSV files, four primary CSV files and the earlier
macOS pass, their per-platform reports, cross-platform work, address-space
and Linux mapping records, and generated tables. The experiments check covers
the ARM64 lab, return masks and directory scaling. Add
`--verify-source` when checking the measured source revision to confirm
the allocator, workload and runner hashes. Run without `--check` to
regenerate the combined tables and standalone HTML file. The cache
access example measures the same 64-byte allocation, two writes and
return through a directly held lease, a Rust thread-local lease and
the hosted allocator. It rotates the order over nine timed rounds
after one warmup and prints each round's total. This one-process
diagnostic is separate from the allocator comparison.

Use a fresh output directory. Every case, allocator and repetition gets
a new process. Each round shuffles the cases with a recorded seed.
Within each block of four rounds (six with `--extended`), a randomized permutation rotates so each
allocator runs in every position once for each case. The runner removes
allocator configuration and preload variables, builds release binaries
from the lockfile and records compiler, CPU count, OS release, page size,
and binary, source, runner and raw-data hashes. Use `--cpu` to record
a more specific processor description when the OS omits the model. A missing sample, process failure,
different operation count or inconsistent application checksum fails the
run. The small Python tests check rejection of damaged runs.

For each process the cost is elapsed wall time divided by total completed
operations across workers. Compare the medians and each allocator's
relative median absolute deviation (MAD). A difference comparable to
dispersion or one clock tick is inconclusive. Channel scheduling, page
faults, cache residency and virtualization can dominate a measurement.
These are workload-specific observations. Avoid averaging unrelated units.

## Rust allocation workloads

The benchmark calls each Rust GlobalAlloc directly using monomorphized
workloads. Bookkeeping, thread state, sample vectors and channels use
the system heap in every run. Worker startup and teardown are excluded
except in churn. Timing includes the start and finish barriers and the
first measured allocation. An operation is an object lifetime unless
otherwise stated.

| Case | Work per operation |
| --- | --- |
| tiny / hot / page | Allocate 16 / 128 / 4096 bytes, touch both ends and free immediately |
| bulk | 64-byte blocks in groups of 4096, reverse-order frees |
| small-random | Replace a random entry in a 1024-entry window with a size uniformly sampled from 1 through 4096 |
| boundaries | Same window with powers of two from 16 through 32768, or one byte to either side |
| mixed | Same window with 32 weighted sizes from 8 B through 64 KiB |
| latency | Same as mixed, time one replacement every 32 iterations including release of the prior occupant. Includes clock cost. A zero means below clock resolution |
| medium | Cycle 4097 B through 128 KiB in a 128-entry window |
| medium-random | Replace a seeded random entry in a 64-entry window. Uniform sizes from 4097 B through 1 MiB. Touch the two ends only |
| aligned | 3000 bytes aligned to 4 KiB or 64 KiB in a 128-entry window |
| zero | Zeroed 128 B to 64 KiB, verify and dirty one byte per 4096 B |
| resize | 48 B, eight resizes up to 64 KiB and down to 128 B, check preservation |
| resize-8, resize-64, resize-256 (opt-in) | Same sequence in lockstep for 8, 64 or 256 live objects. One operation per object lifetime |
| regrow (opt-in) | One operation shrinks a 256 KiB allocation to 64 KiB and grows it back, checking its first byte after each resize |
| large | 2, 3 and 4 MiB, write one byte per 4096 B, immediate release |
| large-random | Per worker replace one of six live 1–12 MiB allocations, writing every 4096 B |
| huge | 17, 24 and 48 MiB, write one byte per 4096 B and free immediately. These bypass the region cache and may reuse the hosted heap's single spare mapping |
| remote / striped / shuffled | One free of a previously touched 64-byte block on another thread. Contiguous partitions, round-robin stripes or a seeded global shuffle. Allocation, shuffling and partitioning are outside timing |
| handoff / fanout / fanin | One to one / one to four / four to one, bounded channels with batches of 64 objects of 64 bytes |
| ring | Four workers each allocate and release a neighbor's batch |
| churn | 128 short-lived workers per scale unit, 512 objects each. Thread count denotes the controller |

Handoff includes queue traffic and backpressure. It cannot isolate the
cost of a remote free. Pure free tests measure the time until each call
returns, including automatic maintenance. They do not force pending
batches or thread caches to drain before stopping the clock.

## Whole-program Rust applications

Each application binary installs its own `#[global_allocator]` for the entire
process. They share [one implementation](src/lib.rs). Input generation
and worker startup are outside the measured interval. Internal allocations
by containers, parsing, formatting and message queues use the selected
allocator. These are generated inputs, independent of Trames.

| Case | Unit | Work |
| --- | --- | --- |
| json | record | Parse a 1024-record nested document with serde_json, add a field and serialize again |
| index | path | Tokenize 8192 paths, build a BTreeMap of posting lists, visit and drop the index |
| tree | node | Recursively build, visit and drop depth-13 binary trees using Box |
| messages | message | Send groups of 64 owned Strings, byte vectors and shared Arc payloads to one or four consumers, then verify and drop them |

## C interfaces and SQLite

[The native driver](src/bin/c-api.rs) calls bo_*, mi_*, the prefixed
jemalloc functions and the system malloc family. The extended run also
calls sn_* and rp* functions. All implementations use the same
function-pointer adapters. These workloads use the C heap's public
allocation and capacity APIs. Buffered bo_* requests use segment metadata.
These tests do not interpose on the host libc.

| Case | Unit | Work |
| --- | --- | --- |
| c-hot | lifetime | 64 bytes, write both ends, read back and free |
| c-mixed | lifetime | Replace a seeded slot among 1024 with one of eight sizes from 16 to 8192 bytes |
| c-resize | lifetime | Six reallocations from 64 B up to 16 KiB and down to 128 B, checking capacity and preservation |
| sqlite | inserted row | Initialize the bundled SQLite engine, open an in-memory database, insert 12,000 rows per scale unit, index, update, delete, group and sort, close and shut down |

SQLite uses the [memory methods interface](https://www.sqlite.org/c3ref/mem_methods.html)
with identical 16-byte rounding and allocator-specific usable sizes. The
driver checks the SQLite version, result count, aggregate checksum and
that SQLite reports zero outstanding bytes after shutdown. The time
includes SQL execution and internal caching.

## Memory

Raw values are process RSS in bytes and, on Darwin, physical footprint
from `proc_pid_rusage`. Windows reports the current
[working set](https://learn.microsoft.com/en-us/windows/win32/api/psapi/ns-psapi-process_memory_counters)
in the resident column. Tables subtract each process's initial measurement.
Freed is sampled immediately
after the burst, idle after 200 ms, and trim after explicit collection.
Final follows release of remaining payloads and another collection.
Survivors must still contain their end markers. Metadata and the system
allocator's bookkeeping affect the baseline. Worker teardown can produce
negative final deltas.

| Case | Requested live payload |
| --- | --- |
| burst / pinned | 16,384 objects of 4096 B, then none or one of every 64 |
| fragmented | 65,536 seeded 1–2048 B objects, then one of every 32 |
| large-live | Ten simultaneous 2–12 MiB mappings totaling 64 MiB, then none |
| idle-workers | 64 workers each hold 512 objects of 64 B, then free them |
| idle-mixed | 16 workers each hold the same 1024 seeded sizes from 1 to 4096 B, then free them |
| large-wave | Four workers each hold the entire large-live set (256 MiB total), then free them |

For the three multi-worker memory cases the baseline follows worker
startup. Workers stay alive through idle sampling. Each worker trims
before the controller trims and the workers exit.

Trim calls bomalloc collect, mi_collect(true), jemalloc thread-cache
flush plus all-arena purge, or system pressure relief / malloc_trim.
The Windows system trial uses HeapCompact on the process heap. Its C and
SQLite workloads pair the C runtime's malloc with _msize.
OS policies differ. On Darwin reusable pages can remain resident, so
compare physical footprint alongside RSS.

## Independent x86-64 runs

The manual [comparison workflow](../.github/workflows/compare.yml)
runs eight rounds at scale four on Linux, Windows or both. The Windows
runner uses [the image's MSYS2 installation](https://github.com/actions/runner-images/blob/main/images/windows/Windows2025-Readme.md#msys2)
for the native library builds. Set the smoke input for a single round at scale one.
It stores only the report, raw CSV and environment as a temporary
artifact. Its CPU model and available parallelism can vary between
jobs. Interpret the results within one job. The regular CI run uses
one smoke round to check correctness and does not gate on timings.

## Initial measurements

The original three-round, scale-one [macOS](results/darwin-initial/README.md)
and [Linux ARM64 in Lima](results/linux-initial/README.md) runs use the
first hosted implementation and an earlier harness at `9965971`. They
are exploratory. The workload set and runner have since changed.
