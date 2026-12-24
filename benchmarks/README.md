# Allocator comparisons

This is a separate workspace. Only the benchmark binary links mimalloc
3.7.3 and tikv-jemallocator 0.8.0 (jemalloc 5.4.0 plus the revision pinned
in Cargo.lock). The system allocator, bomalloc and both competitors are
called through their Rust GlobalAlloc implementations, using the same
monomorphized workloads. The benchmark's vectors, channels, threads and
reporting run on the system heap. The C prefix is outside this comparison.

Run on macOS or glibc Linux with Python 3, Cargo and a C toolchain:

```sh
python3 benchmarks/run.py target/trial --rounds 7 --scale 2
python3 benchmarks/run.py target/trial --report-only
python3 benchmarks/run.py target/focus --cases hot mixed fanout pinned
```

Use a fresh output directory. Every case, allocator and repetition gets
its own process. Order is shuffled with a recorded seed. A nonzero exit,
missing sample or different operation count fails the run. Reports retain
the CSV, binary and source hashes, compiler, CPU count and OS release.
The median absolute deviation (MAD) is relative to the bomalloc median.
Run on an otherwise idle machine. A difference comparable to dispersion
or one clock tick is inconclusive.

## Timed work

Worker threads are ready before timing. The measurement includes start
and finish barriers and the first allocation. It excludes worker startup
and teardown except in the churn case. One operation means one object
lifetime, including any work described below. Parallel results divide
wall time by total completed lifetimes across workers.

| Case | Work per lifetime |
| --- | --- |
| tiny / hot / page | Allocate 16 / 128 / 4096 bytes, touch both ends and free immediately |
| bulk | 64-byte blocks in groups of 4096, reverse-order frees |
| mixed | Seeded replacement in a 1024-entry window, 8 B through 64 KiB, including medium allocations |
| latency | Same window, time one replacement every 32 iterations, including release of the prior occupant. A zero means below clock resolution |
| medium | Cycle 4097 B through 128 KiB in a 128-entry window |
| aligned | 3000 bytes aligned to 4 KiB or 64 KiB, in a 128-entry window |
| zero | Zeroed 128 B to 64 KiB, verify and dirty one byte per 4096 B |
| resize | 48 B, eight resizes up to 64 KiB and down to 128 B, check preservation |
| large | 2, 3 and 4 MiB, write one byte per 4096 B, immediate release |
| large-random | Replace one of six live allocations of 1–12 MiB and write every 4096 B |
| remote / striped | Free previously allocated and touched 64-byte objects on other threads, in contiguous partitions or round-robin stripes. Allocation is outside timing |
| handoff / fanout / fanin | One to one / one to four / four to one, bounded channels with batches of 64 objects of 64 bytes |
| ring | Four workers each allocate and release a neighbor's batch |
| churn | 128 short-lived workers per scale unit, 512 objects each |

Channel costs are included. Handoff measures end-to-end traffic and cannot
isolate the cost of a remote free. Thread count for churn denotes the
controller. For mixed and latency it denotes simultaneous workers.

## Memory

The burst case touches 16,384 4 KiB objects, then frees all. Pinned holds
one of every 64 until after trim. The full measurement is a snapshot, not
a high-water mark. Raw values include process RSS in bytes. On Darwin,
the new runner also records physical footprint from `proc_pid_rusage`. The table subtracts
each process's initial RSS. Idle is measured before explicit collection.
For trim the runner calls bomalloc collect, mi_collect(true), jemalloc
thread-cache flush plus all-arena purge, or the system allocator's pressure
relief / malloc_trim. OS policies differ. On Darwin reusable memory can
remain resident. RSS does not directly measure physical footprint or Jetsam.

## Initial measurements

The initial three-round, scale-one runs on [macOS](results/darwin-initial/README.md)
and [Linux ARM64 in Lima](results/linux-initial/README.md) are exploratory.
They use the first hosted implementation, before performance tuning.
