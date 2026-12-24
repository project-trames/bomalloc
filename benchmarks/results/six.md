# 六家分配器同场对照

[macOS 分项数据](extended-darwin-arm64/README.md) · [Linux 分项数据](extended-linux-arm64/README.md) · [全部吞吐比与同轮胜次](extended.md) · [离线交互图](index.html) · [复现方法](../README.md)

本轮使用 [`9c4a3bd`](https://github.com/project-trames/bomalloc/tree/9c4a3bd7874eedd8822b65896be0c7bc9240a193) 的默认托管堆，已启用按复用情况扩容的页缓存。对手是 mimalloc 3.7.3、jemalloc 5.4.0 系列、snmalloc 0.7.6、rpmalloc 2.0.1 和系统分配器。先跑 Apple M6 上的 macOS，再跑同机的 6 vCPU Lima Linux 虚拟机。两组均为 ARM64。

**混合分配吞吐有竞争力，Linux 的尾延迟仍是主要差距。** 在 46 个吞吐配置中，bomalloc 的单位耗时中位数在 macOS 上有 28 项最低，在 Linux 上有 21 项最低。只看混合分配，1、2、4、8 线程共八个环境与线程数组合中有七个最低。余下的 Linux 四线程与 rpmalloc 相差约 2%。

## 混合负载的尾延迟

每个线程在 1,024 个槽位间随机替换 8 B 到 64 KiB 的对象，每 32 次抽样一次。采样覆盖释放旧对象、分配新对象、写首尾和读钟。四线程每轮合并 65,536 个样本，先求进程内 p99.9，再取六轮的中位数，单位 ns。分项报告取整，此处保留偶数轮中位数的半纳秒。读钟粒度约 42 ns，小于一个刻度的差距要谨慎解读。

| 平台 · 线程数 | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | 系统 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · 1 线程 | 62.5 | 396 | 354 | 166.5 | 42 | 166.5 |
| Linux · 1 线程 | 520.5 | 375 | 542 | 208 | 187.5 | 646 |
| macOS · 4 线程 | 104.5 | 729.5 | 437.5 | 125 | 62.5 | 1729 |
| Linux · 4 线程 | 584 | 645.5 | 542 | 208 | 167 | 792 |

macOS 四线程下，bomalloc 的 p99.9 对 snmalloc 有四轮更低、两轮相同，中位数只差 20.5 ns。rpmalloc 六轮都更低。Linux 四线程下，bomalloc 六轮均高于 snmalloc 和 rpmalloc，中位数分别是它们的 2.81 倍和 3.50 倍。Linux 虚拟机的结果还包含调度和虚拟化的影响。

[上一版六方记录](https://github.com/project-trames/bomalloc/blob/9c4a3bd7874eedd8822b65896be0c7bc9240a193/benchmarks/results/six.md)可用于查看历史表现。评估优化本身的收益请看[新旧版本配对实验](../experiments/refill/README.md)，其中单独回放了触发目录查找的请求。

## 吞吐

下表是墙钟时间除以所有线程合计操作数，再取六轮中位数，单位 ns，越小越好。多线程数值反映整体吞吐。remote 只测分区释放已分配的对象。handoff 包含一对一通道、申请和释放。SQLite 按行计时，含建索引、更新、删除和查询。

| 平台 · 场景 × 线程 | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | 系统 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · mixed × 1 | 4.76 | 11.35 | 15.09 | 8.52 | 6.02 | 28.31 |
| Linux · mixed × 1 | 5.59 | 12.67 | 14.15 | 8.52 | 7.22 | 27.07 |
| macOS · mixed × 4 | 1.79 | 4.99 | 4.54 | 3.15 | 2.03 | 23.25 |
| Linux · mixed × 4 | 2.33 | 5.51 | 4.67 | 3.13 | 2.29 | 8.20 |
| macOS · mixed × 8 | 1.13 | 4.32 | 3.30 | 1.90 | 1.48 | 26.97 |
| Linux · mixed × 8 | 2.05 | 5.53 | 4.11 | 4.43 | 2.29 | 7.18 |
| macOS · medium-random × 4 | 127.84 | 196.88 | 133.21 | 453.55 | 63.09 | 542.08 |
| Linux · medium-random × 4 | 207.15 | 244.32 | 200.93 | 214.29 | 69.40 | 128.74 |
| macOS · c-hot × 1 | 3.85 | 2.16 | 4.21 | 3.06 | 2.29 | 6.42 |
| Linux · c-hot × 1 | 3.73 | 2.21 | 2.54 | 2.40 | 2.19 | 5.31 |
| macOS · c-mixed × 1 | 5.41 | 7.15 | 7.60 | 8.84 | 7.24 | 23.32 |
| Linux · c-mixed × 1 | 5.81 | 7.60 | 6.68 | 9.27 | 7.67 | 20.68 |
| macOS · c-resize × 1 | 83.43 | 101.46 | 146.04 | 79.11 | 84.72 | 206.65 |
| Linux · c-resize × 1 | 82.76 | 112.10 | 140.74 | 76.13 | 83.56 | 56.40 |
| macOS · sqlite × 1 | 761.69 | 727.46 | 754.81 | 755.40 | 746.20 | 789.67 |
| Linux · sqlite × 1 | 760.60 | 730.00 | 770.65 | 767.07 | 809.20 | 786.02 |
| macOS · remote × 4 | 1.04 | 1.47 | 2.59 | 1.58 | 29.81 | 3.39 |
| Linux · remote × 4 | 1.25 | 1.43 | 2.33 | 1.40 | 28.19 | 34.59 |
| macOS · handoff × 2 | 6.74 | 10.90 | 9.23 | 7.92 | 19.58 | 17.88 |
| Linux · handoff × 2 | 77.10 | 78.16 | 81.58 | 78.94 | 77.81 | 80.08 |
| macOS · fanout × 5 | 10.31 | 14.33 | 15.15 | 13.64 | 36.08 | 28.13 |
| Linux · fanout × 5 | 27.79 | 37.09 | 33.17 | 29.09 | 36.25 | 102.87 |
| macOS · json × 4 | 94.75 | 86.81 | 108.26 | 84.37 | 87.00 | 122.53 |
| Linux · json × 4 | 99.56 | 90.16 | 114.22 | 90.21 | 112.24 | 142.97 |
| macOS · tree × 4 | 2.36 | 1.34 | 3.71 | 1.77 | 1.38 | 4.16 |
| Linux · tree × 4 | 2.14 | 1.31 | 3.52 | 1.65 | 1.36 | 3.43 |

- **四线程混合分配**在 macOS 上达到 snmalloc 的 1.76 倍、rpmalloc 的 1.14 倍吞吐，六轮都领先。Linux 上为两者的 1.34 倍和 0.98 倍，对 rpmalloc 仅两轮更快。八线程时，两边都领先 rpmalloc。
- **C 混合尺寸**在两个系统的每轮都快于其余五家。64 B 即分即放仍落后于 mimalloc、snmalloc 和 rpmalloc。SQLite 中两边的 mimalloc 中位耗时都更低。
- **随机中等尺寸**的四线程吞吐在 macOS 和 Linux 分别只有 rpmalloc 的 49% 和 34%。四线程递归树也都落后于 mimalloc、snmalloc 和 rpmalloc。集中归还时的优势不能直接推算到这些应用。

每格依次列出 bomalloc 领先、接近、落后的配置数。用对手的中位耗时除以 bomalloc 的中位耗时，高于 1.05 计领先，低于 0.95 计落后。不同线程数单独计数。分档仅用于描述，不能预测应用提速。

| 环境 | 对 mimalloc | 对 jemalloc | 对 snmalloc | 对 rpmalloc | 对系统 |
| --- | ---: | ---: | ---: | ---: | ---: |
| macOS | 33 / 5 / 8 | 41 / 5 / 0 | 35 / 5 / 6 | 32 / 4 / 10 | 42 / 2 / 2 |
| Linux | 22 / 9 / 15 | 37 / 8 / 1 | 27 / 11 / 8 | 28 / 10 / 8 | 39 / 3 / 4 |

## 空闲内存

下表是释放全部负载并等待 200 ms 后、主动回收前的 RSS 增量中位数，单位 MiB。idle-workers 使用 64 个线程，每个线程处理 512 个 64 B 对象。idle-mixed 使用 16 个线程，尺寸为 1 至 4,096 B。两者都没有覆盖扩容后的多页缓存。large-wave 使用 4 个线程，每个线程处理 2 至 12 MiB 的大块。

| 平台 · 场景 | bomalloc | mimalloc | jemalloc | snmalloc | rpmalloc | 系统 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| macOS · idle-workers | 2.30 | 3.95 | 10.80 | 3.19 | 3.27 | 2.43 |
| Linux · idle-workers | 2.61 | 6.57 | 9.09 | 3.26 | 2.88 | 3.00 |
| macOS · idle-mixed | 42.81 | 41.23 | 42.30 | 41.83 | 49.73 | 36.69 |
| Linux · idle-mixed | 36.68 | 61.38 | 38.83 | 41.64 | 15.97 | 32.06 |
| macOS · large-wave | 30.09 | 257.20 | 9.05 | 256.47 | 142.93 | 256.58 |
| Linux · large-wave | 31.20 | 272.10 | 8.82 | 256.39 | 143.09 | 0.00 |

snmalloc 的 `cleanup_unused()` 只处理已归还的分配器。rpmalloc 2.0.1 的 `rpmalloc_thread_collect()` 为空。分项报告另列回收后的 RSS 和 macOS 物理占用。

## 样本与校验

每个平台 46 项吞吐、2 项采样延迟、7 项内存配置。每项每家分配器运行六轮，规模系数 4，随机种子 1729，每家在每个出场位置各一次，共 3,960 个独立进程。校验覆盖运行顺序、工作量、应用和 C 接口校验和、源码与压测脚本摘要。原始 CSV 和环境记录见 [macOS 数据](extended-darwin-arm64/raw.csv)、[macOS 环境](extended-darwin-arm64/environment.json)、[Linux 数据](extended-linux-arm64/raw.csv)和 [Linux 环境](extended-linux-arm64/environment.json)。
