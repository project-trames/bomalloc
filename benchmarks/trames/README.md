# Trames hosted memory trial

These programs install one process-wide Rust allocator and use the actual
`trames-memory` crate at [7573fc48](https://github.com/project-trames/trames-runtime/tree/7573fc4804fa6386effdd7234bf5af753288f2f0).
The local driver switches the heap for the entire process including
metadata, threads and channels. The runtime still owns its VM mappings
and physical backing. No guest, hypervisor or Firefox process is launched.
The pinned source is extracted from an existing local Git checkout into
an ignored directory. It is never linked into the allocator library.

## Reproduction

Use the pinned runtime toolchain (Rust nightly 2026-10-16), Python 3.9+
and the native dependencies from the [main suite](../README.md).
From the allocator repository root run

```sh
python3 -B benchmarks/trames/trial.py --prepare /path/to/trames/runtime
python3 -B benchmarks/trames/trial.py --record target/mm-trial --label "local machine"
python3 -B benchmarks/trames/trial.py --check target/mm-trial --verify-source
```

The prepare step reads only four committed runtime crates and their
workspace manifest. It verifies the snapshot digest before building.
The check step needs only the CSV, metadata, tables and Python code.
Add `--verify-source` when checking the measured allocator and driver.
The driver uses default runtime features. The trial has its own lockfile
for the runtime's libc version. Each pair uses eight balanced rounds
with seed 1729 and fresh processes, as in the main suite. The harness
computes the expected operation count and checksum independently.

## Work per operation

* **sparse** creates a fresh address space, prepares its hardware layout,
  maps 1 GiB, obtains and releases a task handle, changes the interior
  to read-only, repeats the handle operation and unmaps. It verifies that
  no payload became resident. Each worker repeats this 32,768 times.
* **remap** maps 32 disjoint 16 KiB extents in a permuted order, checks
  zero initialization, writes to each, verifies the values and unmaps
  in reverse order. Each worker reuses the same addresses 2,048 times.
* **fork** creates a copy-on-write child from a populated 1 MiB parent,
  writes and verifies 16 distinct pages, then drops the child. Each worker
  has its own parent, forks 4,096 times and verifies all original pages.
* **handoff** performs the same 4,096 forks with a single producer.
  A consumer receives each child on a bounded channel of capacity four,
  mutates and verifies it, and drops it on the receiving thread.

One or four workers run independently except for the two-worker handoff.
Timing starts at the controller barrier and includes joins. For handoff,
parent construction and the final parent check are outside timing. For
fork, they are included once per worker. Compare allocators on the same
row. Timing includes the runtime operations and all in-loop checks.

## Measurements

The 448 fresh process measurements below use allocator source
[b0300c8](https://github.com/project-trames/bomalloc/tree/b0300c88098a23e450c85d078e6a3bf25c97bcb9).
Runs were sequential on one Apple M6. The two rows per workload use
different worker counts. See [macOS](results/darwin-arm64/README.md)
and [Linux in Lima](results/linux-arm64/README.md) for every median,
relative median absolute deviation and raw sample.

| Trames operation | macOS vs mi / je / System | Linux ARM64 vs mi / je / System |
| --- | ---: | ---: |
| Sparse, 1 worker | 0.78 / 0.99 / 1.47 | 0.80 / 0.90 / 0.96 |
| Sparse, 4 workers | 0.73 / 0.84 / 1.35 | 0.83 / 0.89 / 1.06 |
| Remap, 1 worker | 0.96 / 1.07 / 1.12 | 0.95 / 0.95 / 1.23 |
| Remap, 4 workers | 0.99 / 0.99 / 1.56 | 1.02 / 0.97 / 1.24 |
| Fork, 1 worker | 0.93 / 1.05 / 1.02 | 0.98 / 0.99 / 1.31 |
| Fork, 4 workers | 1.00 / 1.06 / 1.94 | 0.96 / 1.01 / 1.25 |
| Handoff, 2 workers | 1.18 / 1.06 / 1.08 | 1.19 / 1.02 / 2.29 |

Values above 1 favor bomalloc. Handoff beat mimalloc in every round on
both systems. Its lead over jemalloc on Linux was small. The sparse
workload favored mimalloc. The four-worker fork and remap medians were
close to both peers. This trial cannot establish performance under a
whole application or justify changing the default Trames allocator.
