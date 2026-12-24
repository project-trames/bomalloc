# Windows AMD64 allocator comparison

5 cases, 6 fresh processes per cell, scale 4. See [raw measurements](raw.csv), [environment](environment.json) and [work definitions](../../README.md).

Tables show median elapsed nanoseconds per operation. Lower is better. Each throughput ratio divides the competitor's time by bomalloc's time. A ratio above 1 favors bomalloc. MAD shows the relative median absolute deviation in percent for bomalloc, mimalloc, jemalloc, snmalloc, rpmalloc and System in that order.

snmalloc 0.7.6 and rpmalloc 2.0.1 use named entry points. The snmalloc trim step only cleans unused allocators. rpmalloc_thread_collect is a no-op in this release.

## Rust allocation workloads

| Case | Threads | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | System | vs mi | vs je | vs sn | vs rp | MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| resize | 1 | 179.68 | 341.38 | 693.15 | 559.32 | 214.45 | 797.98 | 1.90× | 3.86× | 3.11× | 1.19× | 1.0 / 1.0 / 0.7 / 0.4 / 0.5 / 20.7 |
| resize-8 | 1 | 413.07 | 632.41 | 831.48 | 572.44 | 406.56 | 1423.22 | 1.53× | 2.01× | 1.39× | 0.98× | 1.2 / 0.8 / 0.9 / 0.3 / 0.3 / 0.5 |
| resize-64 | 1 | 726.63 | 1268.93 | 2026.53 | 2669.66 | 832.84 | 3073.56 | 1.75× | 2.79× | 3.67× | 1.15× | 0.3 / 0.7 / 0.9 / 1.3 / 0.9 / 1.7 |
| resize-256 | 1 | 1161.17 | 1433.63 | 3606.50 | 4791.83 | 6100.09 | 6449.46 | 1.23× | 3.11× | 4.13× | 5.25× | 3.3 / 0.6 / 3.4 / 0.5 / 2.2 / 2.3 |
| regrow | 1 | 33.67 | 2216.13 | 241.55 | 1976.27 | 14.07 | 83.48 | 65.83× | 7.17× | 58.70× | 0.42× | 0.4 / 0.4 / 0.7 / 0.2 / 1.1 / 0.7 |
