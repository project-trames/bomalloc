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
