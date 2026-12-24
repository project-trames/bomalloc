# Darwin arm64 allocator comparison

5 cases, 6 fresh processes per cell, scale 4. See [raw measurements](raw.csv), [environment](environment.json) and [work definitions](../../README.md).

Tables show median elapsed nanoseconds per operation. Lower is better. Each throughput ratio divides the competitor's time by bomalloc's time. A ratio above 1 favors bomalloc. MAD shows the relative median absolute deviation in percent for bomalloc, mimalloc, jemalloc, snmalloc, rpmalloc and System in that order.

snmalloc 0.7.6 and rpmalloc 2.0.1 use named entry points. The snmalloc trim step only cleans unused allocators. rpmalloc_thread_collect is a no-op in this release.

## Rust allocation workloads

| Case | Threads | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | System | vs mi | vs je | vs sn | vs rp | MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| resize | 1 | 268.88 | 354.89 | 442.87 | 482.17 | 254.64 | 595.07 | 1.32× | 1.65× | 1.79× | 0.95× | 1.4 / 1.9 / 0.6 / 0.5 / 1.0 / 1.3 |
| resize-8 | 1 | 357.75 | 584.81 | 687.97 | 538.07 | 360.89 | 788.64 | 1.63× | 1.92× | 1.50× | 1.01× | 1.7 / 0.7 / 1.3 / 0.6 / 0.8 / 2.0 |
| resize-64 | 1 | 414.41 | 678.69 | 905.53 | 880.63 | 405.46 | 849.88 | 1.64× | 2.19× | 2.13× | 0.98× | 1.2 / 0.6 / 0.7 / 3.0 / 1.0 / 0.6 |
| resize-256 | 1 | 577.03 | 753.27 | 995.70 | 1571.10 | 1242.35 | 881.96 | 1.31× | 1.73× | 2.72× | 2.15× | 4.9 / 2.5 / 3.2 / 7.5 / 3.4 / 2.1 |
| regrow | 1 | 16.52 | 2051.83 | 167.57 | 1900.98 | 7.95 | 90.78 | 124.20× | 10.14× | 115.07× | 0.48× | 3.7 / 4.6 / 5.4 / 6.1 / 0.4 / 5.0 |
