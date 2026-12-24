# Linux aarch64 allocator comparison

5 cases, 6 fresh processes per cell, scale 4. See [raw measurements](raw.csv), [environment](environment.json) and [work definitions](../../README.md).

Tables show median elapsed nanoseconds per operation. Lower is better. Each throughput ratio divides the competitor's time by bomalloc's time. A ratio above 1 favors bomalloc. MAD shows the relative median absolute deviation in percent for bomalloc, mimalloc, jemalloc, snmalloc, rpmalloc and System in that order.

snmalloc 0.7.6 and rpmalloc 2.0.1 use named entry points. The snmalloc trim step only cleans unused allocators. rpmalloc_thread_collect is a no-op in this release.

## Rust allocation workloads

| Case | Threads | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | System | vs mi | vs je | vs sn | vs rp | MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| resize | 1 | 391.09 | 374.60 | 593.60 | 562.35 | 366.51 | 79.72 | 0.96× | 1.52× | 1.44× | 0.94× | 2.1 / 1.0 / 3.3 / 0.3 / 4.3 / 5.7 |
| resize-8 | 1 | 479.54 | 701.48 | 790.65 | 607.45 | 428.95 | 1507.74 | 1.46× | 1.65× | 1.27× | 0.89× | 1.5 / 0.7 / 0.6 / 0.6 / 2.2 / 1.2 |
| resize-64 | 1 | 494.15 | 766.27 | 864.89 | 1183.82 | 450.68 | 1962.52 | 1.55× | 1.75× | 2.40× | 0.91× | 2.0 / 1.7 / 0.6 / 5.6 / 0.7 / 0.5 |
| resize-256 | 1 | 631.23 | 805.83 | 951.62 | 1964.49 | 2334.06 | 2165.92 | 1.28× | 1.51× | 3.11× | 3.70× | 2.3 / 1.3 / 0.4 / 6.9 / 0.4 / 1.1 |
| regrow | 1 | 22.84 | 1867.23 | 1795.89 | 1774.12 | 10.86 | 869.76 | 81.76× | 78.64× | 77.68× | 0.48× | 13.7 / 4.5 / 1.9 / 1.3 / 5.6 / 1.6 |
