# Rust 分配器对照

[macOS ARM64 分项表](darwin-arm64/README.md) · [Linux ARM64 分项表](linux-arm64/README.md) · [工作量定义](../README.md)

**bomalloc 在混合分配和消息传递中领先。ferroc 更擅长批量分配与递归树。talc 在单线程连续调整大小时最快。** 本轮三个分配器同场运行。与[六方记录](../results/six.md)的进程和依赖锁文件不同，不跨批次排名。

下表每格依次为 bomalloc 领先、接近、落后的吞吐配置数。对手的中位耗时除以 bomalloc 的中位耗时，大于 1.05 计领先，小于 0.95 计落后。线程数不同分别计数。分档用于描述，不代表统计置信度。

| 环境 | 对 ferroc | 对 talc |
| --- | ---: | ---: |
| macOS | 32 / 1 / 9 | 39 / 0 / 3 |
| Linux | 30 / 4 / 8 | 40 / 0 / 2 |

## 重点场景

每个平台三列依次为 bomalloc、ferroc、talc。吞吐列出每次操作的墙钟时间中位数，单位 ns。p99.9 单位为 ns。末两行为空闲 RSS 增量，单位 MiB。

| 场景 × 线程 | macOS bo | ferroc | talc | Linux bo | ferroc | talc |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| hot × 1 | 2.27 | 2.73 | 9.23 | 2.43 | 3.08 | 11.32 |
| bulk × 4 | 1.16 | 0.99 | 118.02 | 1.27 | 1.05 | 123.41 |
| mixed × 1 | 5.05 | 9.86 | 22.31 | 7.29 | 11.16 | 27.11 |
| mixed × 4 | 1.78 | 3.12 | 143.51 | 2.25 | 3.33 | 172.77 |
| p99.9 × 4 | 125.00 | 83.00 | 40562.50 | 583.50 | 458.00 | 36187.50 |
| medium-random × 1 | 319.93 | 1266.20 | 177.68 | 502.04 | 360.02 | 292.21 |
| medium-random × 4 | 129.79 | 749.27 | 250.35 | 211.79 | 416.35 | 406.46 |
| resize × 1 | 274.17 | 400.27 | 35.52 | 361.21 | 516.96 | 38.92 |
| remote × 4 | 1.13 | 1.47 | 33.84 | 1.19 | 1.30 | 33.85 |
| handoff × 2 | 7.23 | 14.30 | 94.65 | 75.99 | 80.91 | 84.17 |
| json × 4 | 97.61 | 90.91 | 1740.44 | 104.16 | 87.70 | 2049.91 |
| tree × 4 | 2.42 | 1.54 | 92.07 | 2.30 | 1.45 | 124.74 |
| messages × 5 | 49.52 | 98.45 | 162.92 | 100.60 | 125.23 | 218.67 |
| idle-mixed × 16 | 42.78 | 65.98 | 32.22 | 36.77 | 36.14 | 1.38 |
| large-wave × 4 | 30.08 | 350.31 | 257.89 | 31.29 | 0.16 | 2.07 |

- 四线程 mixed 中，bomalloc 对 ferroc 的吞吐比在 macOS 和 Linux 分别为 1.75 和 1.48，两边各六轮都更快。四线程 p99.9 则是 ferroc 每轮都更低。macOS 的中位数差距约一个时钟刻度。
- 四线程递归树中，ferroc 两边每轮都领先 bomalloc。把队列、字符串和共享对象计入五线程消息传递后，bomalloc 两边每轮都更快。
- resize 从 48 B 开始，连续调整八次，最大到 64 KiB，再缩到 128 B。talc 两边的中位耗时均低于 40 ns。这里检查数据保留，没有统计原地调整的次数。
- large-wave 共申请并触碰 256 MiB。空闲时 bomalloc 在两边都保留约 30 MiB，ferroc 和 talc 的 RSS 则随平台大幅变化。只触碰首尾的 medium-random 不能代表密集写入的内存成本。

## 配置

同一台 Apple M6 先运行 macOS，再运行 6 vCPU 的 Lima Linux 虚拟机。各平台 42 个吞吐、2 个延迟和 7 个内存配置。每个配置每家六轮、两次完整轮换，每个位置两次。规模系数 4，种子 1729，共 1,836 个独立进程。每轮打乱配置顺序。八线程在 Linux 中超过虚拟 CPU 数。此批次只比较 Rust 接口。

- bomalloc 用默认托管堆，分配器代码与 `b7aa785` 相同。
- ferroc 使用[上游提交 8044048](https://github.com/Js2xxx/ferroc/tree/8044048c6a54bef92c8b062e6666888e55534108) 的 1.0.0-pre.5，默认特性和 `Ferroc`。crates.io 的 pre.3 无法在本次 nightly 上编译。
- [talc 5.2.0](https://docs.rs/talc/5.2.0/talc/) 用 `TalcLock`、默认分箱和 spinning_top 0.3.1 的 `RawSpinlock`。三方都提供进程级共享分配入口。talc 由 `GlobalAllocSource<System>` 动态取还内存，默认最小块 1 MiB。所有线程共用一把自旋锁，结果包含锁竞争和系统堆的成本，不能推广到单线程无锁、预留固定内存或每线程独立堆的用法。

[工作量定义](../README.md)与主压测共用。微基准直接调用各自的 `GlobalAlloc`，记录和消息通道使用系统堆。应用每家一个可执行文件，全程安装对应的全局分配器。吞吐表取墙钟时间除以总操作数的中位数。混合延迟每 32 次替换计时一次，含释放旧对象、申请、写首尾及读钟。表中 p99.9 为进程内分位数的中位数，约 42 ns 的时钟粒度会影响短操作。

RSS 取释放后等待 200 ms、主动回收前相对初始值的增量。原始 CSV 还保留后续阶段，bomalloc 调用 collect，ferroc 调用 collect(true)，talc 由内存源随释放处理，没有额外的主动清理步骤。系统堆可能保留已退还的内存。

## 复现

在仓库根目录运行，使用两份环境记录中对应的 Rust nightly。首次构建需要拉取固定版本的依赖。输出目录应当不存在。

```sh
python3 -B benchmarks/rust-peers/trial.py target/rust-trial --verify-source
for host in darwin-arm64 linux-arm64; do
    python3 -B benchmarks/rust-peers/trial.py "benchmarks/rust-peers/$host" --check --verify-source
done
```

仅核对归档时可以省略 `--verify-source`。校验覆盖 CSV 摘要、运行顺序、操作数、应用校验和、分位数顺序、内存负载和分项表。
