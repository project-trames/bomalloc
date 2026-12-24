# Segment fill diagnostic

Run `cargo bench --locked --bench scaling`. Each row is the median of five
fills with a fresh arena and a preallocated vector of addresses. The timed
section includes the source, allocation and saving each pointer. It stops
before freeing. The benchmark does not write the payload, simulate application
lifetimes, measure RSS or compare against other allocators. After the timer it
returns every object and verifies that collection releases the exact budget.

Run `cargo bench -p bomalloc-core --locked --features bench-counters --bench scaling`
to count directory searches, linked headers examined and territories tried.
That build omits the timer. The count excludes final collection and newly
initialized segments. The two largest requests also exercise 128 and 512
segments, up to 1 GiB of backing. Payloads are untouched.

The 4,097 B request now fits seven times per 32 KiB slice, or 441 times
per segment. The current two-page comparison uses 4,609 B. The historical
experiment below predates that size-class change.

## Shard search experiment

The [directory hint](ownership.md#skipping-full-chains) stores an
unsuccessful page search for a suffix of one shard. Only its segment
number and length survive the walk. Newly prepended segments are checked
first. Page returns and collection invalidate the record. The diagnostic
build checks that each dense fill of 128 KiB or 1 MiB runs examines
exactly one previous header per allocation after the first.

These are paired measurements against `29c9c5a`, using the same benchmark
and rustc 1.101.0-nightly (4ebd25825) with optimization level 3. Each
column gives the median of twelve process medians in ns per allocation
on an Apple M6. The order of the two processes alternates. The header
counts come from separate instrumented builds and are totals per fill.

| Bytes | Segments | Headers before → after | macOS arm64 before → after | Linux arm64 VM before → after |
| ---: | ---: | ---: | ---: | ---: |
| 131072 | 32 | 944 → 479 | 177.10 → 173.40 | 260.35 → 242.70 |
| 131072 | 128 | 9920 → 1919 | 254.10 → 208.25 | 393.25 → 271.40 |
| 131072 | 512 | 137984 → 7679 | 518.65 → 274.25 | 1022.05 → 330.80 |
| 1048576 | 32 | 496 → 31 | 2326.15 → 2237.65 | 3772.85 → 3454.50 |
| 1048576 | 128 | 8128 → 127 | 3149.25 → 2564.95 | 5309.65 → 3955.85 |
| 1048576 | 512 | 130816 → 511 | 7309.60 → 4045.35 | 15014.40 → 4694.40 |

Both 512-segment rows improved in all twelve pairs on each host. In
small fills there is little to skip. For example the 4609-byte control
at eight segments changed from 19.70 to 20.80 ns on macOS and from
25.45 to 26.05 ns in Linux. A workload with frequent page returns or
mixed small slabs can still require a full walk. Allocation time here
excludes freeing, which now also invalidates one word per returned run.

Read the [macOS pairs](../benchmarks/experiments/scaling/darwin-arm64.csv)
or [Linux pairs](../benchmarks/experiments/scaling/linux-arm64.csv).
To reproduce, point `--prior` at a checkout of the baseline. The script
builds the current benchmark twice, changing only the core source tree.

```sh
python3 -B benchmarks/experiments/scaling.py benchmarks/experiments/scaling/linux-arm64.csv
python3 -B benchmarks/experiments/scaling.py target/pairs.csv --prior ../bomalloc-prior
```

## Page search experiment

On macOS ARM64 with rustc 1.101.0-nightly (4ebd25825), the initial page
search repeatedly examined adjacent occupied pairs of pages as a segment
filled. The replacement scans down by contiguous occupied runs, carrying
free space across word boundaries.

The same benchmark was built with the page map from `4306cb1` and with
the run scan. The two binaries ran in alternating order across six pairs.
Values below are medians of the six reported medians, in ns per allocation.

| Request | Segments | Candidate-by-candidate search | Run scan |
| ---: | ---: | ---: | ---: |
| 4,097 | 1 | 513.7 | 20.3 |
| 4,097 | 8 | 610.7 | 19.5 |
| 4,097 | 32 | 549.5 | 22.0 |
| 131,072 | 1 | 152.8 | 116.7 |
| 131,072 | 8 | 181.6 | 134.7 |
| 131,072 | 32 | 250.8 | 172.9 |

The 64-byte and 4,096-byte controls use the small-object route and bypass
the page search. Results there varied across launches. This measurement
supports the search change for densely packed runs only. Alternating occupied
and free pages can still require many iterations, and finding a suitable
segment can still require visiting multiple chains.
