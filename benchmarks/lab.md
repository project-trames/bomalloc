# Allocator mechanism experiments

Run on an otherwise idle macOS or Linux machine with the same prerequisites
as the [comparison suite](README.md).

```sh
python3 -B benchmarks/lab.py target/lab --rounds 12 --scale 4 --verify-source
python3 -B benchmarks/lab.py target/lab --report-only
python3 -B benchmarks/lab.py target/layout --groups layout
python3 -B benchmarks/lab.py target/returns --groups order line packets remote
python3 -B benchmarks/lab.py target/idle --groups roles huge
```

Each trial starts a fresh process. The runner rotates a shuffled order per
case so each mode has equal exposure to each position over 12 rounds. It
records the schedule, source and executable hashes, every measurement and
all diagnostic counts. An independent `counts` build runs once per mode
and case. Its diagnostics can perturb scheduling. Only the `lab` build
produces timings. Neither feature is enabled by default in the allocator.
The report shows medians and relative median absolute deviations. Use the
same revision and machine for paired experiments.

## Layout and C calls

Three replays use 16-byte alignment. The first passes the requested length
to the Rust global allocator. The second reserves 16 extra bytes and
offsets the returned pointer without storing metadata. The last calls the
real `bo_*` functions through opaque function pointers. The C heap uses
segment metadata through 128 KiB and a prefix beyond that limit for
these 16-byte-aligned requests. The comparison includes both differences
in heap layout and the call boundary.

The mixed case uses the C comparison's eight sizes, seed and 1,024 live
slots. It repeats a precomputed 262,144-step trace per scale unit, keeping
the window alive across repeats. Each replacement allocates before freeing
the old object, writes both ends and reads the leading marker upon release.
Other replacement tests change the sizes only. The query case times size
lookups on a prebuilt window. It checks that capacity covers the
request and hashes the logical length so all three traces agree. The resize unit is one complete chain from
64 to 97, 256, 1,024, 4,096, 16,384 and 128 bytes with a marker check at
each step. These traces exclude generation, and their absolute times
should be compared within this experiment.

SQLite uses exactly the [comparison SQL and adapters](src/sqlite.rs) to
capture the real allocation, free, resize and size-query sequence before
timing. It closes the database, verifies shutdown, collects the heap and
replays the resulting trace on all paths. The unit here is **one callback**.
The separate application trial measures the live SQL workload per inserted
row. The replay reproduces lifetimes and sizes, with synthetic payload
touches. Each platform records its own sequence. The runner verifies both
the SQL checksum and an address-independent sequence signature within
a platform.

The diagnostic record groups counts by requested length. The stride is
fresh allocation class or logical page capacity including any prefix
and padding. Resizing may retain more capacity. Direct mapping sizes
exclude source-specific padding. A resize counts at its destination
length. Copy counts measure the minimum payload preserved on moves,
using the smaller of the old and new logical lengths. Only the synthetic
prefix path adds its 16-byte offset to `copied`. The C heap may copy
additional slack. Older records without `buffered_limit` used prefixes
for every C allocation and are checked against that model.

## Publication and ownership

* `order` fills four sources with 64-byte objects. One worker frees them
  linearly, cycling sources after 1, 4, 16 or 64 objects, or in a global
  permutation. The first measurement includes the final flush. Reissue
  uses the original contexts and includes a first-byte write. The arena
  limit is exactly the original working set. Sorting both address sets
  checks for duplicates and missing objects outside the timer.
* `line` verifies every word and bit using live addresses. In each wave
  four workers write different quarters of one word, distinct words on
  one 64-byte line, or words on distinct 128-byte lines. Each worker
  releases 128 objects per wave. The workers synchronize at the start of
  a wave and can drift within it. The reported release time sums the
  slowest worker duration of each wave. The raw `wall_ns` also includes
  barrier costs. These are controlled stress tests, with the same number
  of publications within each mode.
* `remote` uses the hosted heap with automatic collection enabled or
  deferred, with one or four contiguous partitions. It records bytes
  reserved before and after free, then reissues and touches all objects.
  Reissue starts after worker joins. Joining and explicit final collection
  are excluded from the combined time.
* `packets` has four producers, four bounded channels of depth eight and
  one consumer. Every step takes one 64-object packet from each source.
  Only the order of consumption varies. Random order permutes one set of
  256 inputs. The control transmits equally sized opaque tokens without
  heap operations on the tested allocator. Queue overhead and overlap
  depend on the schedule, so subtracting the control is inappropriate.

P99 is a **batch** duration. It covers 256 frees for `order`, one
four-worker wave for `line`, or receiving and consuming 256 objects for
`packets`. The latter includes channel waits. Every scale has at least
252 such samples. The diagnostics count successful local returns, bin
hits, items entering Pending, interrupted masks, published masks,
outstanding objects reclaimed by a drain or retirement, the largest
private batch, sweeps and released bytes. The release operation is a
single atomic fetch-or. There is no compare-exchange retry statistic.

## Alternate publication policies

```sh
python3 -B benchmarks/experiments/pending.py target/pending --verify-source
python3 -B benchmarks/experiments/pending.py target/pending --report-only
```

This opt-in experiment creates a temporary copy of the workspace, builds
the unmodified single-word control and substitutes the template only in
that copy. Changing the internals of Pending may require adapting the
template. The default 12 rounds give every variant two turns in each
position. The cold probe and the counted trials run separately from
timing. No candidate is linked into the published allocator.

The two- and four-word versions check the last hit first. When full they
publish the least recently used group or the largest by object count
(ties use recency). All share a 16 KiB limit on the sum of the strides.
The first five variants also share a 16-object limit. `four-wide` allows
64 in total, keeping the 16-object limit per word. Peak is the number
just before a possible publication, across all words in one context.
The same-budget variants may publish one partial group and keep the others.

Before timing each variant, the probe checks mixed strides, an arena
with no room to grow, an explicit flush, a domain switch and destruction
of the returning local. It then offers a single object from a different
segment, followed by fifteen objects from each of 256 other words.
Collection while the consumer is parked tests whether that cold object
still pins a segment. The consumer then publishes all pending returns
and the test requires complete reclamation. This gives a concrete lower
bound on how long a cold group can linger. No background worker or
wall-clock deadline for reclamation is assumed.

## Worker retention and huge mappings

Four workers keep buffered locals with hosted-style automatic collection
on an explicit arena backed by the OS. Two pairs exchange objects three
times, swapping producer and consumer after each wave. All workers
remain parked during memory sampling. The sparse stress case offers one
4 KiB object per source segment to the receiving cache and releases all
other objects directly to the arena. This deliberately maximizes pinning.

Compare no hint, collection from the controller alone, worker flushes
alone, and flushes followed by controller collection. Diagnostics walk
the private bins during quiescence to count occupied bytes, capacity
and distinct referenced segments. Other pins, including leases and
pending masks, can also keep segments alive. The resumed measurement
averages four worker-local first batches of 256 allocations including
page touches. A worker's waiting time is outside this interval.

The hosted huge-buffer cases release one or two large allocations.
Growth adds a small backing request after the second return. Measure
one full allocation and page touch after 150 ms idle. The role tests
use the same idle interval. Report reserved bytes separately from process
RSS and Darwin physical footprint. Process-wide deltas include harness
storage. The final assertion requires zero reserved bytes after joins
and explicit collection.

## Linux mapping density

```sh
python3 -B benchmarks/experiments/mapping.py target/mapping --rounds 12 --verify-source
python3 -B benchmarks/experiments/mapping.py target/mapping --report-only
```

The runner builds the same binaries with default features and with
`--no-default-features` and alternates them on one Linux host. The latter
omits the allocator's THP hints. For segment growth and remote returns,
it also builds two temporary copies with the consecutive limit changed
from seven to three or fifteen. Use a multiple of four rounds so each
variant runs in each position equally often. Kernel policy can still
produce huge pages in any group. The archived environment records the kernel's THP
settings, including its defragmentation policy. Nothing is changed in
sysfs. Recording requires readable `/proc/self/smaps_rollup`.

The Linux hosted heap on 4 KiB base pages checks residency with
[mincore](https://man7.org/linux/man-pages/man2/mincore.2.html) only on
growth after exhausting a final small-object slice. All 504 data pages
of the previous segment must be resident. The source then requests
[MADV_HUGEPAGE](https://man7.org/linux/man-pages/man2/madvise.2.html)
before the first write to a fresh segment. The query is a snapshot.
Success of the hint does not imply a particular page size. Seven
successive hints force a fresh observation on an unhinted mapping.
After a change in density, up to seven hinted 2 MiB segments can
still follow the last dense sample along one chain. Concurrent chains
have independent samples. The process can have more such memory.

For each object size, 64 B and 4096 B, one thread fills 32 segments
(64 MiB reserved, 63 MiB payload). The system allocator stores the
pre-touched pointer array. Time covers allocation, recording the pointer
and writing the first byte as specified. Verification reads only the
initialized bytes before the separate free interval. All intervals
exclude process memory sampling and the final explicit collection.

| Pattern | First-byte writes |
| --- | --- |
| none | Zero |
| sparse | One per 32 KiB slice |
| dense | Every object |
| fade | Dense for five segments, then sparse |
| late | None for four segments, then dense |

RSS and `AnonHugePages` are deltas from the pre-allocation snapshot.
Retained bytes count allocator backing immediately after free. The
remote group reuses the partition test above at 16, 32, 64 and 128 MiB.
Its combined time includes reissue and first touches. The control
workloads come from the main comparison suite. Only its latency case
reports per-operation P99. For all groups `faster_rounds` counts rounds
with lower elapsed time than that round's unhinted control.

The `regions` experiment fills four independent 31.5 MiB large-run regions.
Each 2, 4, 8 or 16 MiB request takes one additional 64 KiB storage unit
because of its prefix. The respective counts per region are 15, 7, 3 and 1.
The full backing is always 126 MiB. At the end, 31.5 MiB of backing remains
warm until explicit collection. These sizes describe reserved bytes.
The measured RSS and anonymous huge pages depend on actual page use.

Here `dense` writes one byte every 4 KiB and `sparse` writes one byte
every MiB. The first object of **each** region is dense in `fade` and
sparse in `late`. All following objects have the opposite pattern.
The 16 MiB case has no second object and omits these two transitions.
The `none` case makes no payload writes. The cache still writes its
prefix. The separate random-size control recycles six live allocations
per worker and touches one byte per logical page.

On a growing region, Linux samples the previous 64 KiB unit, excluding
the first page written by the allocator. A positive sample requires
residency of all 15 remaining pages. One observation permits an interior
hint excluding the next sample. Two permit a hint over the remaining
unused prefix. A failed placement can pass a single observation to a
new region in that search. See the [ownership rules](../docs/ownership.md#large-mappings).
Only the ordinary and default builds run the region tests.

## Wide allocations and sparse address spaces

```sh
python3 -B benchmarks/experiments/span.py target/span --rounds 12 --verify-source
python3 -B benchmarks/experiments/span.py target/span --report-only
```

Requires a 64-bit process. Each configuration runs in a new process
with a balanced order across rounds. The harness uses the system heap
for its own vectors. Failed allocations and unavailable reservations
are counted separately and never included as timings. A process crash,
inconsistent marker or incorrect address set fails the run.

### Contiguous allocation

The four allocators each receive one 16-byte-aligned request. On Unix
the sizes are 64, 256, 1024, 4097, 16384 and 65536 MiB. Windows uses 64
and 256 MiB because [committing virtual memory](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-virtualalloc)
can charge the full allocation against the system commit limit.

Every successful trial writes 128 distinct one-byte markers equally
spaced across the request including the first and last byte. This covers
offsets beyond 32 bits. The warm read loop visits the 128 addresses in
a fixed permutation 1024 times. Verification checks the checksum and
each marker separately. The reported cycle sums allocation, first
writes and free, excluding snapshots, warm reads and validation.
It does not measure the cost of initializing the entire buffer.
RSS deltas include allocator metadata. Darwin physical footprint can
include page tables. Sparse access can still cause large physical
allocations when the kernel backs a mapping with huge pages.

The separate Linux policy experiment uses identical `Arena` APIs and
the same byte limit, with either `OsSource` or a test-only anonymous
source using [MAP_NORESERVE](https://man7.org/linux/man-pages/man2/mmap.2.html).
The latter accepts only these direct layouts. A successful reservation
cannot guarantee that future writes will have backing. Linux ignores
that flag under [strict overcommit accounting](https://docs.kernel.org/mm/overcommit-accounting.html).
No sysctl is changed. The default allocator never selects this source.

### Address span at fixed occupancy

The controlled experiment tests only bomalloc-core. It reserves a
single inaccessible range with alignment padding. Exactly 64 distinct
2 MiB segments become writable. The first and last are at the two ends
of the chosen span. Interior positions are evenly spaced, rounded down
to segment boundaries. Spans are 128 MiB, 4 GiB, 64 GiB and 1 TiB.
The range uses `mmap` and `mprotect` on Unix and separate reservation
and commit calls on Windows. Pre-touch activates 128 MiB of backing.
The gaps stay inaccessible. The test source only lends out each
segment once. Mapping setup and teardown are timed separately.

For 64 B, 4 KiB, 128 KiB and 1 MiB layouts, fill every segment to
capacity. Read one marked byte per object, cycling through the 64
segments at each offset. Four synchronized workers then each return a
contiguous partition through a batched local. The original context
reissues all objects and writes a marker. The cycle is the wall time of
the release phase plus reissue with writes, divided by total objects.
Workers start outside that interval. Two barrier crossings and the final
mask flush are included. With 1 MiB objects there are just 64 returns,
so synchronization can dominate.

A second transfer measures reissue without payload access and writes
the markers in a separate pass. Neither pass is subtracted from the
first. Sorting the numeric addresses after every fill verifies the
span, object count in each segment, disjointness and equality of all
three address sets. Finally, collection must return each segment
exactly once before releasing the reservation.
