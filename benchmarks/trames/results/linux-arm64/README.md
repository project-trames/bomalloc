# Linux ARM64 (Lima, 6 vCPU)

[Workload definitions](../../README.md) · [CSV](raw.csv) · [Environment](environment.json)

Median wall microseconds per completed operation across all workers. Lower is better. Ratios divide peer time by bomalloc time. Counts show paired wins for bomalloc over mimalloc, jemalloc and System in eight rounds. Relative MAD uses the allocator column order.

| Case | Workers | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | vs sys | Wins | MAD % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| sparse | 1 | 0.977 | 0.781 | 0.881 | 0.943 | 0.80× | 0.90× | 0.96× | 0 / 0 / 3 | 3.9 / 3.1 / 4.0 / 3.3 |
| sparse | 4 | 0.345 | 0.287 | 0.305 | 0.366 | 0.83× | 0.89× | 1.06× | 1 / 1 / 7 | 5.7 / 7.0 / 1.8 / 1.6 |
| remap | 1 | 29.347 | 27.865 | 27.849 | 36.183 | 0.95× | 0.95× | 1.23× | 3 / 0 / 8 | 2.3 / 2.9 / 3.4 / 2.8 |
| remap | 4 | 8.576 | 8.739 | 8.352 | 10.663 | 1.02× | 0.97× | 1.24× | 7 / 1 / 8 | 0.9 / 2.8 / 1.5 / 4.0 |
| fork | 1 | 17.627 | 17.336 | 17.436 | 23.122 | 0.98× | 0.99× | 1.31× | 5 / 7 / 8 | 4.7 / 4.2 / 3.8 / 9.6 |
| fork | 4 | 5.302 | 5.109 | 5.337 | 6.646 | 0.96× | 1.01× | 1.25× | 3 / 4 / 8 | 3.6 / 2.0 / 3.9 / 1.7 |
| handoff | 2 | 14.646 | 17.359 | 14.935 | 33.538 | 1.19× | 1.02× | 2.29× | 8 / 6 / 8 | 0.5 / 0.7 / 1.2 / 3.2 |
