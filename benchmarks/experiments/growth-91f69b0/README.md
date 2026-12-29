# C 无前缀分配的扩缩和缓存边界 · 2026-12-29

**建议保留正式版，后续以 `bound` 为研究对照。** [上一轮](../prefixless-a7e8a96/README.md)留下了三个问题。这次把它们拆开测了。

- 页块反复扩缩时，复用原有的原地扩缩逻辑，能消除上一版原型的大量搬移。即使每次都原地成功，首轮仍比正式版慢 6.6%–16.6%。
- 连续扩容后从 16 KiB 缩至 128 B，旧原型有时保留 4096 B。按小对象所在的 32 KiB 区域记录对齐上界后，普通测试链回到了 128 B。邻居请求过高对齐时仍可能保留 4096 B。
- 大块分配使用新地址标记后，`64 MiB − 16 B` 恢复复用。代价是小对象需要跳过部分起始地址，打破了核心库的一项布局测试。

基线为 [91f69b0](https://github.com/project-trames/bomalloc/tree/91f69b01636cae8fb80a144b033774397040688a)。全部变体在临时副本中生成。正式库、C 头文件、打包配置与版本均未改动。

## 先看常用路径

下表是 `bound` 对同轮正式版的耗时变化中位数。**负值更快**，每格 12 对独立进程。客户端直接调用动态库。两批实验都重测了正式版和 `bound`，首轮与复测分开统计。

| 首轮 bound · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 固定 64 B | −12.8 | −12.0 | −32.2 | −13.4 | −7.6 |
| 混合小对象 | −9.6 | −19.3 | −23.3 | −22.4 | −14.1 |
| 混入 8 KiB | −11.1 | −21.0 | −20.2 | −20.8 | −14.0 |
| 批量 64 B | −7.1 | −7.9 | −22.6 | −9.7 | −15.2 |
| 跨线程归还 | −8.1 | −7.5 | −13.6 | −6.1 | −6.9 |
| 混合并查询容量 | +4.4 | −9.6 | −11.4 | −8.3 | −13.6 |
| 连续扩缩并查询容量 | −1.5 | +3.9 | −0.3 | −0.3 | −2.9 |

固定 64 B、混合、混入 8 KiB、批量四项合计，首轮 240 对全胜，第二批 239/240。两批共用相同的基线和候选二进制。跨线程的计时包含线程创建和等待。查询容量在 Mac 上两次都慢了约 4%，在其他四个环境更快。

## 拆开三个机制

[生成脚本](grow.py)复用前一轮的 [hint](../prefixless-a7e8a96/hint.py)。普通分配满足请求不超过 128 KiB、对齐不超过 4096 B 时交付整档可写容量。超出范围仍有前缀。空指针查询仍返回 0。

| 变体 | 在哪个实现上改 | 只看什么变化 |
| --- | --- | --- |
| `base` | 正式版 | 16 B 前缀记录原始长度和对齐 |
| `hint` | 上轮原型 | 每个 2 MiB 段增加 512 个字节的页表项。小对象按档距推断对齐，连续页块用第二页的表项存对齐 |
| `mark` | hint | 普通直映块用 4 KiB 对齐加 16 B 偏移，避免额外填充 |
| `once` | hint | 根据旧档号在同一次线程本地缓存访问内完成页块扩缩或分配、复制和归还 |
| `combo` | hint | 同时启用 mark 和 once |
| `bound` | combo | 每段另加 64 B，按小对象所在的 32 KiB 区域记录对齐上界 |
| `packed` | combo | [每页一个 16 位原子字段](packed.py)，低字节为档号，高字节为对齐指数，每段共 1024 B |

这些表都放在已有 32 KiB 段头内。表项 255 表示走前缀。新的小对象区域或页块分配时才重设相应信息。存活期间不改小对象档号，更强的对齐通过原子的最大值更新记录。页块由独占的扩缩操作在成功后更新档号并重新带上对齐。变体也会改变共用核心的 Rust 路径。

### 连续扩缩

从 64 B 开始，依次申请 97、256、1024、4096、16384、128 B，每步查询容量。每个进程重复 131072 条链。表中每行的比较对象均为所在批次的 `base`。

| 连续扩缩 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| hint | −3.1 | +2.5 | +8.9 | +11.0 | +8.3 |
| mark | −1.9 | +3.1 | +9.9 | +11.5 | +9.1 |
| once | −1.6 | +6.8 | +3.9 | +5.1 | +0.8 |
| combo | −0.3 | +4.1 | +4.7 | +4.3 | +1.0 |
| bound | −1.5 | +3.9 | −0.3 | −0.3 | −2.9 |
| 复测 bound | −1.1 | +2.8 | −0.7 | +0.5 | −2.8 |
| 复测 packed | −2.4 | +0.5 | −2.1 | −3.9 | −3.4 |

`mark` 对这条链帮助有限。单独引入 `once` 后，三个 x64 环境的损失收窄，两个 ARM64 环境速度下降。再记录对齐上界后，Windows 和 WSL2 在首轮接近持平，PVE 快 2.9%。Lima 在两批都慢，分别为 3.9% 和 2.8%。

| 少做一步的对照 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 不逐步查询 · hint | −8.5 | −6.0 | +10.5 | +15.3 | +5.7 |
| 不逐步查询 · bound | −3.8 | −0.3 | −2.6 | −4.7 | −6.3 |
| 再去掉末次收缩 · hint | −6.6 | −2.3 | +10.9 | +13.2 | +7.3 |
| 再去掉末次收缩 · bound | −1.7 | −2.6 | +2.4 | −4.6 | −5.3 |

[chain 和 climb](pressure.c)额外统计地址是否不变，不能拿它们和 `resize` 的差值当作一次查询的成本。`chain` 在五个环境的每轮都发生六次地址变化。旧原型会把档距恰好为 4096 B 解读成应用要求了 4096 B 对齐。最后一次收缩时，`hint`、`mark`、`once`、`combo` 的可写容量均为 4096 B，`bound` 和 `packed` 均为 128 B。

**邻居会改变结果。** 在 [Miri 对照](miri-tests.rs.in)里，先放入要求 4096 B 对齐的 4096 B 对象，再在同一 32 KiB 区域放一个普通的 4096 B 对象。将后者缩至 128 B 时，`bound` 仍保留 4096 B，`packed` 返回 128 B。前者继续扩容后两者都保住了显式对齐。按页记录缩小了影响范围，同页共享和缓存复用仍可能传递过强的对齐。这里测的是可写容量，无法直接换算为 RSS。

### 能否真正原地完成

[按档扩缩](resize-key.rs.in)优先复用同档。连续页块复用核心的[页块扩缩](resize-pages.rs.in)，扩容先尝试取得紧邻页，缩容交回尾页。不能原地完成时先分配新块，成功才复制旧容量与新请求中较小的字节数、归还旧块。跨越带前缀边界时另走回退路径。

| 单次缩小再放大 · ns | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32→8→32 KiB · base | 16.07 | 18.39 | 33.44 | 34.82 | 135.49 |
| 32→8→32 KiB · hint | 130.54 | 124.92 | 75.51 | 74.33 | 548.33 |
| 32→8→32 KiB · bound | 17.88 | 20.38 | 37.34 | 37.34 | 157.07 |
| 128→32→128 KiB · base | 15.69 | 17.74 | 33.39 | 34.72 | 134.51 |
| 128→32→128 KiB · hint | 479.25 | 478.94 | 958.06 | 977.63 | 4976.99 |
| 128→32→128 KiB · bound | 17.82 | 20.30 | 37.90 | 37.21 | 156.85 |

| 对正式版的剩余开销 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32 KiB · bound | +11.3 | +9.5 | +11.2 | +7.1 | +15.4 |
| 32 KiB · packed | +12.3 | +7.2 | +12.5 | +5.2 | +11.9 |
| 128 KiB · bound | +13.3 | +13.4 | +12.9 | +6.6 | +16.6 |
| 128 KiB · packed | +11.3 | +10.6 | +11.7 | +5.6 | +12.6 |

每进程分别执行 32768、8192 对扩缩。每一轮都检查最终容量并统计两次调用的地址变化。`hint` 与 `mark` 保持原地址的次数均为 0。正式版和所有采用 `once` 的候选分别达到 65536/65536、16384/16384。邻页被占时必须搬移，另由 [paths.c](paths.c) 验证两块数据完整。这里是重复使用同一块的热测，无法推算碎片化堆上的原地成功率。

### 直映和缓存

正式版的[分档缓存](../../../crates/bomalloc-core/src/cache.rs)接收到 16 MiB 为止的合格直映块，宿主的[单块缓存](../../../crates/bomalloc/src/host.rs)接收大于 16 MiB 且不超过 64 MiB 的块。两者都要求底层对齐不超过 4096 B。上限按包含前缀等开销的布局计算。

`hint` 为普通直映块额外预留 32 KiB + 32 B 来安放特定地址标记。改用 `mark` 后，底层只需要请求长度加 16 B，底层对齐改成 4096 B。释放时先看用户地址是否满足 `p % 4096 == 16`，命中就直接读前缀，避免拿直映地址去读池化段头。大块显式高对齐仍沿用旧回退，可能要求至少 2 MiB 的底层对齐，本轮未给出其性能结论。

| 64 MiB − 16 B 分配归还 · ns | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| base | 91.80 | 45.09 | 168.16 | 113.36 | 428.55 |
| hint | 13816.41 | 2638.97 | 10180.27 | 4207.02 | 30159.71 |
| mark | 87.89 | 48.67 | 178.91 | 119.42 | 437.27 |
| bound | 99.61 | 45.74 | 170.31 | 114.98 | 438.01 |

| 其他直映点 · bound · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 MiB + 1 B | +3.7 | +4.9 | +1.2 | +2.3 | +6.4 |
| 16 MiB − 16 B | +6.0 | +1.9 | +4.1 | +1.8 | +6.8 |
| 24 MiB | +17.6 | +12.7 | +3.4 | +6.8 | +13.5 |
| 64 MiB + 1 B | +0.0 | +2.4 | +7.5 | +1.9 | −0.4 |

在 64 MiB − 16 B 处，五个环境的正式版与所有带新标记的候选在释放后、收集前均保留了 67112960 B，旧标记为 0。超过 64 MiB 后各版都为 0。16 MiB − 16 B 处的旧标记换到了单块缓存，反而快了 17.3%–56.9%，这个数字只反映重复申请同一尺寸的行为。24 MiB 稳态复用仍比正式版慢，不能把上限恢复解释成大块路径整体提速。

[pressure.c](pressure.c) 每对只读写首尾，1 MiB + 1 B、24 MiB 各重复 32768 对，三个边界点各 256 对。保留量来自 `bo_reserved_bytes`，包括分配器内部开销。每个进程末尾都执行 `bo_collect` 并断言保留量归零。

## 把对齐与档号合在一起是否划算

`packed` 能一次读取档号和对齐，省去扩缩时另查表项。在第二批，五个环境的连续扩缩相对同轮 `bound` 快了 0.7%–4.6%，混合小对象慢了 0.5%–5.5%。下面仍以正式版为基准。

| 第二批 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 固定 64 B · bound | −12.9 | −12.8 | −32.5 | −14.0 | −7.5 |
| 固定 64 B · packed | −9.8 | −6.9 | +29.3 | −11.5 | −7.6 |
| 混合 · bound | −9.2 | −20.1 | −22.8 | −22.0 | −14.0 |
| 混合 · packed | −6.4 | −17.2 | −18.3 | −19.7 | −13.5 |
| 容量查询 · bound | +4.1 | −9.4 | −11.1 | −8.6 | −13.5 |
| 容量查询 · packed | +0.1 | −8.0 | −15.5 | −9.6 | −13.6 |

**Windows 同一客户端复核。** [固定尺寸补测](fixed.py)把同一份 EXE 分别放到三个 DLL 旁边，再单独编译一份由参数传入尺寸的 EXE，同样在三个 DLL 间共用。每种组合 12 轮，每轮 4194304 对。下表给出每对中位数和相对正式版的配对变化。

| 测法 | base ns | bound ns | packed ns | bound | packed |
| --- | ---: | ---: | ---: | ---: | ---: |
| 编译期固定 64 B | 6.90 | 4.65 | 8.95 | −32.5% | +29.4% |
| 运行时 64 B | 6.77 | 4.58 | 7.25 | −32.2% | +6.9% |
| 运行时 512 B | 6.79 | 4.59 | 7.24 | −32.6% | +6.6% |
| 运行时 4096 B | 8.17 | 4.57 | 7.25 | −43.9% | −11.2% |
| 运行时 8192 B | 8.15 | 4.56 | 7.25 | −44.2% | −11.4% |

在 16、32、48、64、80、128、512 B 七个运行时尺寸上，`packed` 慢 5.5%–8.0%。固定 64 B 的约 29% 损失可复现，幅度受调用代码影响。两个候选的字段宽度、对齐元数据粒度和代码生成都不同，现有数据无法归因到某条原子指令。

## 应用和 Rust 路径

以下使用仓库的 [c-api 回调](../../src/bin/c-api.rs)和 Rust 基准，scale 为 2。Windows 原生只测了动态库，空格用横线标出。`latency4` 报四线程 Rust 负载的 p99.9，其余按每操作耗时。这里和外部 C 进程的编译、链接与调用方式不同。

| bound 首轮 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| C 混合回调 | +6.6 | +6.3 | — | −12.2 | −20.7 |
| C 扩缩回调 | −0.5 | −0.6 | — | +2.1 | +1.6 |
| SQLite | 0.0 | +0.9 | — | +4.0 | −0.1 |
| Rust 热分配 ×1 | +0.6 | +0.7 | — | −0.8 | +1.2 |
| Rust 混合 ×4 | −4.1 | +0.0 | — | +3.0 | −2.0 |
| Rust 小对象随机 ×4 | −1.0 | +1.4 | — | +5.6 | −3.7 |
| Rust p99.9 ×4 | +10.9 | −2.6 | — | −3.5 | +8.2 |
| 复测 C 混合回调 | +6.6 | +6.5 | — | −11.4 | −20.7 |
| 复测 Rust p99.9 ×4 | −11.7 | +2.7 | — | +0.5 | +3.6 |

ARM64 的混合回调两批都慢，Linux x64 都快。SQLite 除了 WSL2 首轮 +4.0% 外，变化落在 ±1.3% 内。Mac 的 Rust p99.9 两次方向相反，PVE 两次偏慢，尚不能保证尾延迟和其他路径没有退化。

## 正确性和采用条件

1. 五个环境在计时前运行 [原生检查](make.py)，包括动态加载、ABI、跨线程、容量、重分配失败、显式对齐、阻塞扩容和缓存边界。候选临时把 ABI 与扫描程序中的容量相等断言改成下界检查，另用 [stress.c](../prefixless-a7e8a96/stress.c) 核对预期整档容量及清零。正式版保持原断言。[头文件](../../../include/bomalloc.h)描述可写长度，现有调用方仍可能用它还原请求长度。正式采用需要明确语义变化并检查这类调用方。
2. Mac 上未改测试的工作区结果为正式版 84/84，`bound` 和 `packed` 各 83/84。两者均未通过 [batch.rs 的连续布局断言](../../../crates/bomalloc-core/tests/batch.rs#L92)。原因是 16 B 档第二个对象位于偏移 32，预期为 16。每个 32 KiB 区域原有 2048 个起点，`hint` 去掉最后一个，`mark` 及衍生版本跳过八个、剩 2040 个，某些非二次幂档也受影响。新标记只在首次划出时跳过起点，归还位图继续用物理下标。[单独的槽位实验](slots.py)按合法偏移重新生成期望集合，保留打乱、归还、重领、去重和回收断言，两种变体均通过全部 49 档。这项补测不能代替原布局约束。
3. 在 Mac 的 Miri 上，两个候选各通过三项定向检查，覆盖容量边界、失败保留、邻页占用、显式对齐与邻居效应，以及 Rust 原地收缩后被 C 复用。既有宿主指针恢复路径触发了整数转指针警告，Miri 可能漏掉指针来源问题。未据此判定跨线程生命周期或全部平台都已验证。
4. 下一步优先把标记带来的空槽限制在 C 分配域，或找到保持核心布局的识别方式。若要另建一套池、给所有分配加查表或分叉维护两套页块扩缩，先保留正式版。之后再单测 ARM64 回调与同一编译条件下的页块元数据更新。当前没有足够证据切换默认实现。

## 数据与复测

[首轮汇总](results.csv) · [第二批汇总](packed.csv) · [Windows 补测](windows/fixed.json) · [顺序和执行](matrix.py) · [离线审计](audit.py) · [上一轮设计](../prefixless-a7e8a96/README.md) · [C 热路径对照](../c-path-5434244/README.md)

| 环境与首轮清单 | 首轮数据 | 第二批清单 | 第二批数据 |
| --- | ---: | --- | ---: |
| [macOS ARM64](mac/meta.json) | [1404](mac/samples.jsonl) | [清单](mac/packed.json) | [828](mac/packed.jsonl) |
| [Linux ARM64 · Lima](lima/meta.json) | [1404](lima/samples.jsonl) | [清单](lima/packed.json) | [828](lima/packed.jsonl) |
| [Windows MSVC x64](windows/meta.json) | [1152](windows/samples.jsonl) | [清单](windows/packed.json) | [576](windows/packed.jsonl) |
| [Linux x64 · WSL2](wsl/meta.json) | [1404](wsl/samples.jsonl) | [清单](wsl/packed.json) | [828](wsl/packed.jsonl) |
| [Linux x64 · PVE 裸机](pve/meta.json) | [1404](pve/samples.jsonl) | [清单](pve/packed.json) | [828](pve/packed.jsonl) |

共 6768 + 3888 条主实验记录，另加 360 条 Windows 复核。每批 12 轮，轮内随机排列场景，每个场景以随机初始顺序循环轮换，使每个版本占据各顺序位置的次数相等。PVE 与 WSL2 使用完全相同的 Linux x64 二进制。Lima 和 Mac 共享一台机器，WSL2 和 Windows 共享另一台，各环境结果分别报告。

原生场景每操作的耗时由独立进程内的计时区间除以操作数得到，时间包含校验与首尾写入。CSV 的 `vs_base_pct` 是逐轮相除后取中位数，`wins_base` 为严格更快的轮数，`mad_base_pp` 为逐轮变化相对中位数的绝对偏差中位数，单位为百分点。首轮另列对 `hint`、第二批另列对 `bound` 的配对值。`same_addresses` 是每进程原地次数的中位数，`final_usable` 和 `reserved` 的单位为字节，后者在 [traffic.c](../prefixless-a7e8a96/traffic.c) 部分场景取计时中保留量，在压力测试中取释放后保留量。

在本目录执行 `python3 -B audit.py` 可用标准库校验十份主实验数据的 SHA-256、运行顺序、操作数、可用的校验和与分位数顺序，对比二进制清单并重建 CSV。`python3 -B fixed.py` 单独核对 Windows 补测。清单提供二进制哈希，仓库不含构建产物。

从仓库根目录重建实验时使用一次性目录，需要 Python 3、C 工具链和指定的 Rust nightly。下面以 macOS 为例，Linux 使用相应的环境名。只跑动态库时在两次 `make.py` 后都加 `--native`。

```sh
set -eu
exp="$PWD/benchmarks/experiments/growth-91f69b0"
work=$(mktemp -d)
git archive 91f69b0 .cargo Cargo.toml Cargo.lock crates include checks \
  benchmarks/Cargo.toml benchmarks/Cargo.lock benchmarks/build.rs benchmarks/src \
  benchmarks/experiments/prefix benchmarks/experiments/tail-c/followup/windows \
  benchmarks/experiments/c-path-5434244/sweep.c \
  benchmarks/experiments/prefixless-a7e8a96 | tar -x -C "$work"
cd "$work"
cp -R crates orig
cp benchmarks/experiments/c-path-5434244/sweep.c .
prev=benchmarks/experiments/prefixless-a7e8a96
cp "$prev"/*.py "$prev"/*.rs.in "$prev"/*.c .
cp "$exp"/*.py "$exp"/*.rs.in "$exp"/*.c "$exp"/*.cmd .
export RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync Cargo.toml deps >deps.cfg
cat deps.cfg >> .cargo/config.toml
python3 -B make.py
python3 -B matrix.py mac
python3 -B make.py --packed
python3 -B matrix.py mac --packed
python3 -B audit.py mac
```

在 Windows 上准备同样的副本与 vendor 目录，使用 MSVC x64。依次运行 `test.cmd`、`python -B matrix.py windows`、`test.cmd --packed`、`python -B matrix.py windows --packed`、`fixed.cmd`。两个命令文件使用本次机器的 Visual Studio 2022 Community 和用户目录下的 radioconda，其他安装可在已配置编译器的终端直接运行相应 Python 脚本。PVE 使用 WSL2 每批生成的 `bin/` 和同一套脚本执行 `matrix.py pve` 及第二批的 `--packed`。

在同一个临时副本复核正确性。需要 Miri、rust-src 以及对应工具链已准备好的 Miri sysroot。下面保留原始工作区失败结果，再单独运行槽位对照。

```sh
for mode in base bound packed
do
  python3 -B grow.py "$mode"
  if ! cargo test --workspace --offline --locked --no-fail-fast >"$mode.log" 2>&1
  then
    grep -E 'FAILED|panicked|^error' "$mode.log"
  fi
done
python3 -B grow.py base
python3 -B slots.py
python3 -B model.py bound
python3 -B model.py packed
diff -qr orig crates
```
