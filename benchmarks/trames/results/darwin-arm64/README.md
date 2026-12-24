# macOS ARM64 (Apple M6)

[Workload definitions](../../README.md) · [CSV](raw.csv) · [Environment](environment.json)

Median wall microseconds per completed operation across all workers. Lower is better. Ratios divide peer time by bomalloc time. Counts show paired wins for bomalloc over mimalloc, jemalloc and System in eight rounds. Relative MAD uses the allocator column order.

| Case | Workers | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | vs sys | Wins | MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| sparse | 1 | 0.891 | 0.695 | 0.881 | 1.306 | 0.78× | 0.99× | 1.47× | 0 / 2 / 8 | 4.1 / 3.0 / 2.2 / 3.3 |
| sparse | 4 | 0.392 | 0.285 | 0.331 | 0.528 | 0.73× | 0.84× | 1.35× | 0 / 0 / 8 | 8.2 / 8.0 / 8.3 / 10.9 |
| remap | 1 | 28.743 | 27.641 | 30.705 | 32.250 | 0.96× | 1.07× | 1.12× | 2 / 7 / 6 | 4.3 / 5.1 / 3.7 / 2.7 |
| remap | 4 | 8.821 | 8.728 | 8.775 | 13.778 | 0.99× | 0.99× | 1.56× | 2 / 6 / 8 | 5.5 / 9.5 / 3.7 / 3.5 |
| fork | 1 | 17.178 | 16.054 | 17.983 | 17.600 | 0.93× | 1.05× | 1.02× | 1 / 7 / 7 | 2.6 / 3.4 / 3.8 / 5.0 |
| fork | 4 | 5.236 | 5.211 | 5.530 | 10.174 | 1.00× | 1.06× | 1.94× | 4 / 7 / 8 | 7.2 / 6.0 / 6.7 / 9.3 |
| handoff | 2 | 12.757 | 15.116 | 13.507 | 13.723 | 1.18× | 1.06× | 1.08× | 8 / 8 / 8 | 3.8 / 4.2 / 4.1 / 2.5 |
