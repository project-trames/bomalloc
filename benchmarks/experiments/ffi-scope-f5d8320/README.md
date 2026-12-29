# C 分配不改变 Rust 堆 · 2026-12-29

**分配和释放必须属于同一套接口、同一个分配器实例。** 跨语言可以借用指针，也可以把释放函数随所有权一起传递。C 侧的地址标记、容量记录、堆和线程缓存由 `bomalloc-ffi` 自己管理。Rust 保留完整槽位、现有 `Layout` 规则和回收行为。这个边界适用于两个入口链接在同一程序里的情况。

本轮建议保留 `pages` 作为 C 实验基线，暂不替换发布版。相对正式版，外部 C 混合分配在五个环境中节省 **8.3%–22.2%** 时间。固定 Rust 可执行文件、只替换 C 动态库时，纯 Rust 对照变化 **−1.2% 到 +0.8%**。重新链接整个程序仍可观察到差异，ARM64 的回调路径也有回退。

## 怎样判断一个调用是否合法

| 内存来自 | 使用与归还方式 |
| --- | --- |
| Rust 的 `Vec`、`Box` 或 `GlobalAlloc` | C 可在约定的生命周期内借用。Rust 负责析构或用原分配器和匹配的布局释放。需要 C 接管时，由拥有者导出相应的销毁函数 |
| 某个实例的 `bo_malloc`、`bo_calloc`、对齐分配 | 两种语言都可用该实例的 `bo_realloc`、`bo_free`。不能交给系统 `free`、另一个动态库副本或 Rust 的 `GlobalAlloc::dealloc` |
| 第三方库暂借的数据 | 按第三方库的有效期读取。需要长期保留时复制到自己的缓冲区 |

[头文件](../../../include/bomalloc.h)和 [FFI 文档](../../../crates/bomalloc-ffi/README.md)已经限制了释放接口。即使底层碰巧共享同一个 Arena，Rust 需要匹配的 `Layout`，C 指针还可能偏移了一个前缀。禁止交叉释放不需要在热路径查询归属、探测外来指针或自动转发。调用方负责按约定归还。本轮没有故意用错误接口释放指针。

### 约定相同，底层仍可能互相影响

[当前 FFI](../../../crates/bomalloc-ffi/src/lib.rs)调用 Rust 的 `BoGlobalAllocator`。两个 crate 作为 Rust 依赖链接到同一个宿主实例时，共享段、线程缓存和管理操作。Rust 正确释放的槽位也可能从缓存发给下一笔 C 申请。[上一轮 host](../lanes-220f712/README.md)因此要让 Rust 一起避开 `地址 % 4096 == 16` 的槽位。只规定调用者各自释放，无法消除缓存复用产生的约束。

这次分开验证了三种连接方式。

- **只使用 Rust**。不增加面向 Rust 的 C 标志、元数据、地址筛选、额外分支或对齐要求。
- **同一 Cargo 依赖图**。让 C 有自己的堆实例、段和 TLS。禁止把 C 配置通过 Cargo 特性合并到公共 Rust 堆里。只分开外层缓存也不够，首次划分槽位的规则和段内记录必须跟着堆一起隔离。
- **单独打包的动态库**。本轮五个环境中，正式版动态库和宿主链接的 Rust 分配器已经各有实例。保留这种边界即可。结果仅覆盖本轮动态链接方式，静态库和其他符号合并方式需要分别验证。

### 真实例子 · Rust 保存 SQLite 查询结果

[原有 SQLite 基准](../../src/bin/c-api.rs)通过[回调表](../../src/sqlite.rs)让 SQLite 使用 `bo_*`，没有把运行基准的 Rust 程序也改用 bomalloc。[新增用例](both.rs.in)显式安装 `BoGlobalAllocator` 作为 Rust 全局分配器，在同一进程里把 SQLite 查出的路径逐条复制到 `Vec<Vec<u8>>`。关闭数据库、关闭 SQLite 并执行 `bo_collect()` 后，逐条检查 8,192 个文件名，共 149,722 字节，两版均通过。

[macOS 结果](mac/both.json)以 MiB 为单位。下表是预留量，不能用来推算常驻物理内存。共享堆的两个读数指向同一笔预留。

| 阶段 | 正式版同一宿主合计 | 隔离版 Rust | 隔离版 C | 隔离版合计 |
| --- | ---: | ---: | ---: | ---: |
| 建表前 | 2 | 2 | 0 | 2 |
| SQLite 和 Rust 结果同时存活 | 2 | 2 | 2 | 4 |
| 关闭 SQLite 并调用 C 回收，Rust 结果仍存活 | 2 | 2 | 0 | 2 |

分堆改变了同一宿主内 `bo_reserved_bytes`、`bo_collect`、`bo_thread_*` 的作用范围。正式采用时应明示它们只观察和管理 C 堆。Rust 自己的统计和回收也只面向自己的堆。多出来的空闲段、每线程缓存和代码体积要单独评估。

## 哪些东西真的没有变

[生成器](isolate.py)仅在独立归档中生成两个私有测试 crate，复用[上轮扩缩代码](../growth-91f69b0/README.md)。每次生成前后逐文件对照公共 `bomalloc` 与 `bomalloc-core`，构建时检查 Cargo 注册表依赖保持不变。[构建脚本](compile_scope.py)记录同一 Rust 客户端实际使用的两份 `.rlib` 的 SHA-256。在每个环境内，正式版和五种原型的这两份文件分别完全一致。WSL2 和 PVE 共用 Linux x64 二进制。

[双入口检查](dual.rs.in)交错保留 Rust 和 C 各 2,048 个 16 B 对象。Rust 地址始终按 16 B 连续，32 KiB 区域的 2,048 个位置全部可用。C 原型独立避让标记。持有 Rust 缓存对象时改变 C 局部性和自动回收设置，刷新、回收 C 侧后，Rust 仍拿回原缓存地址。分配线程将两类对象的所有权移交给另一线程，接收方核对内容并分别调用原接口释放。还检查了 Rust 页块缩小和 C 再分配时的容量。

小批量测试里，共享时计一次 2 MiB，隔离后各 2 MiB。1,024 槽位的混合负载里两版合计都为 4 MiB。纯 C 同时持有 65,536 个 16 B 对象时，macOS 的预留从 4 降到 2 MiB。分堆的额外成本取决于两边同时存活的对象和粒度。

### 固定 Rust 客户端与重新链接的区别

下文均给出相对正式版的同轮耗时变化中位数，单位为 %，负值更快。`pages` 为 C 独立堆加大块和页块优化。每格 12 对独立进程。

| 测试 | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 重新链接，计时只用 Rust | −0.6 | +2.1 | −3.3 | +0.7 | +5.6 |
| 固定客户端，只替换动态库，计时只用 Rust | −0.5 | +0.2 | −1.2 | +0.8 | −0.7 |
| 重新链接，交错使用两个入口 | −4.6 | −5.6 | −3.1 | −8.1 | −12.6 |
| 固定客户端，只替换动态库，交错使用 | −0.4 | +0.7 | −2.7 | −3.7 | −7.9 |

[固定客户端](native.py)移除对 FFI rlib 的依赖，只编译一次消费者，给四份动态库各配相同字节的程序。每个进程在计时前用 25 B 请求识别前缀或整档容量，验证 C 已分配时 Rust 预留为零，释放并回收后开始计时。普通双入口客户端每次运行 2²⁰ 笔，动态库客户端为 2²² 笔。两者都使用同一尺寸序列，偶数槽归 Rust，奇数槽归 C。两个表内对照的基线和链接方式不同。

PVE 上重新链接时 Rust 单入口慢 5.6%，12 对均慢，第二批同一二进制慢 4.8%。固定客户端后差距没有重现。可以确认 Rust 库产物和缓存规则没变。最终程序的代码布局、链接和执行环境仍会影响耗时，目前无法把回退归因于其中某一项。

### 四线程 Rust 尾延迟

原有 Rust 基准 `bomalloc-compare` 也随依赖图重新链接。五个候选在同一环境里的这个程序互相逐字节一致，与正式版的程序哈希不同。主批中 `pages` 在 WSL2 的 p99.9 慢 16.8%，同轮变化的中位绝对偏差为 14.6 个百分点。相同候选二进制在 WSL2 的三个标签下分别慢 14.4%、7.6%、16.8%。

[长样本复核](rust_tail.py)把每个四线程进程从 1,048,576 笔提高到 8,388,608 笔。同一轮重复运行两次相同的基准和两次相同的候选，顺序平衡。先在轮内对每个版本的两个 p99.9 取均值，再算同轮相对变化。WSL2 为 **+3.1%**，PVE 为 **+1.0%**。这是对长样本的独立比较。样本长度会改变冷启动在分位数中的权重，不能直接把长短测试的绝对分位数相减。Rust 尾延迟尚不能承诺完全没有回退。

## C 侧值得保留的改动

| 版本 | 在上一行基础上的变化 |
| --- | --- |
| `base` | 正式实现，始终保存请求长度和对齐前缀 |
| `own` | 独立 C 堆。请求至多 128 KiB 且对齐至多 4 KiB 时使用无前缀容量方案，按段内记录取档距。普通直映指针用页内偏移 16 标识，C 小对象跳过冲突起点 |
| `direct` | 普通带前缀大块统一使用 4 KiB 底层对齐和 16 B 偏移。申请和释放走简化布局，容量查询只读档距或前缀长度。显式强对齐保留通用路径 |
| `pages` | 先尝试在原地址伸缩 2–32 页的对象。第二页一直属于原对象，保留其对齐记录。成功时只更新首个档号。紧邻位置占用时转到搬迁逻辑，不重复尝试原地增长 |
| `carry` | 用直接传值的冷函数处理线程缓存不可借用时的归还，减少热路径为回退保存的状态 |
| `limit` | 释放时用档号上界判断是否走前缀路径。合法存活块只会给出有效档号或前缀哨兵，便于编译器合并边界判断 |

[页块实现](try-pages.rs.in)只在 C 私有堆调用。页块缩小后仍超过原容量一半时可以沿用原容量。需要更强对齐的 4,097–4,608 B 请求仍可走通用路径，允许迁移。所有迁移都必须满足原对齐保证。普通请求在同一个小对象区域遇到过更强对齐的邻居时可能保留更大的容量。

| 主要 C 用例 · 相对正式版 % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| pages · 固定 64 B | −13.1 | −14.0 | −7.0 | −17.8 | −6.2 |
| pages · 混合小对象 | −8.3 | −20.1 | −16.6 | −22.2 | −14.4 |
| pages · 混入 8 KiB | −10.8 | −18.4 | −14.3 | −17.3 | −13.5 |
| pages · 批量 | −9.5 | −9.6 | −17.7 | −9.4 | −10.7 |
| pages · 跨线程归还 | −15.0 | −5.1 | −13.9 | −5.6 | −7.2 |
| pages · 混合加容量查询 | −4.9 | −16.2 | −5.7 | −8.7 | −13.4 |
| own · 24 MiB | +17.9 | +14.3 | +2.8 | +6.4 | +14.8 |
| pages · 24 MiB | −3.0 | −0.6 | −3.3 | −0.9 | −3.3 |
| direct · 32 ↔ 8 KiB | +12.6 | +10.8 | +11.9 | +6.6 | +14.7 |
| pages · 32 ↔ 8 KiB | −8.9 | −9.5 | +1.0 | −3.9 | −7.4 |
| direct · 128 ↔ 32 KiB | +10.1 | +11.5 | +12.4 | +5.8 | +15.8 |
| pages · 128 ↔ 32 KiB | −10.4 | −9.9 | +1.5 | −3.0 | −5.0 |
| pages · 混合回调 | +7.2 | +5.7 | — | −7.2 | −20.0 |
| pages · SQLite | +0.1 | +1.4 | — | −0.3 | +0.8 |

两种往返扩缩的每一次缩小和增长都保持原地址，差异出现在同一原地操作的耗时上。Windows 的两项仍小幅回退。大块只写首尾字节，结果主要体现映射与复用开销。64 MiB 减 16 B 的普通请求释放后均预留 67,112,960 B，64 MiB 加 1 B 的请求释放后均为零。16 MiB 减 16 B 在 macOS 仍慢 7.7%，不应把 24 MiB 的结论推广到所有大块。

`bo_malloc_usable_size` 在候选中给出保证可写的整档容量。比如 25 B 可返回 32 B。macOS 上一批均匀 1–256 B 对象请求合计 8,416,015 B，报告容量 8,907,056 B，多 5.8%。这是可写容量差，不等于 RSS。依赖精确请求长度的调用者需要单独评估兼容性。

### ARM64 的回调开销

[长样本](extended.py)使用和第二批相同的 `c-api` 文件，把混合回调从每进程 524,288 笔增至 8,388,608 笔。每格括号为相对正式版更快的轮数，共 12 轮。

| 回调耗时变化 % | pages | carry | limit |
| --- | ---: | ---: | ---: |
| macOS ARM64 | +8.9 (0) | +8.2 (0) | +1.8 (2) |
| Lima ARM64 | +7.2 (0) | −0.1 (6) | +1.0 (5) |

间接调用和最终链接方式会改变观测结果。普通客户端中通过函数指针访问同一签名的 `shim`，`pages` 在两个 ARM64 环境分别快 2.3% 和 9.8%。使用现有 ThinLTO 基准中的 SQLite 风格适配器时却明显变慢。不能仅凭两者差异断言根因是某一条指令。

`limit` 缩小了 ARM64 回调差距，但在 Windows 的固定 64 B 上比正式版慢 2.6%，同批 `pages` 快 5.8%。`carry` 在 macOS 的 32 ↔ 8 KiB 往返复测中慢 1.2%，同批 `pages` 快 9.7%。目前不建议按平台分叉。继续优先保留同一个简洁实现。

## 验证、限制和复现

- 以 [f5d8320](https://github.com/project-trames/bomalloc/tree/f5d83200e074c434e412867520ff7c0c59f49332) 为基线。仅记录实验，正式源码、C 头文件、构建配置和版本都不变。实验生成私有 crate 用来验证边界。正式实现宜复用同一套源码，让两种堆分别实例化，避免长期维护两份实现。保持 C 专有的状态和策略在私有实现中，已有 Rust 实例无需判断调用者的语言。
- macOS 上 `pages` 工作区测试通过 90 项，含原有 84 项和两个临时私有 crate 的 6 项。五个原型各通过 5 项 [Miri 检查](check_scope.py)，覆盖声明对齐、不同对齐的邻居、被阻挡时的迁移、跨直映边界、失败保留旧内容、零填充和线程缓存已借用。原地测试从 128 KiB 先缩小再长回原范围，避免假设初始 32 KiB 分配后一定还有可用的相邻页。宿主使用整数恢复指针时 Miri 提示可能漏报，测试不构成严格指针来源或并发正确性证明。
- 五环境计时前运行 ABI、尺寸扫描、压力、动态加载、路径与双入口检查。候选的临时 C 客户端把精确长度断言改为容量下界，并复用[上一轮检查](../lanes-220f712/prepare.py)。原有 Rust 布局断言保持原样。Windows 使用 MSVC，包含原生 C 与双入口测试，未运行 ThinLTO 的 SQLite 和四线程 Rust 基准。
- 12 轮，每四轮轮换一次各候选的位置。第一批 6,864 个进程，第二批 3,936 个，macOS 第二批原样复测 816 个，固定 Rust 客户端 480 个，ARM64 长回调与 Linux x64 长尾延迟各 96 个，共 **12,288** 个计时进程。macOS 第二批的基线 64 B 从主批 3.42 ns 跳到 5.58 ns，相同二进制复测为 3.61 ns。两批均保留，未合并。五个执行环境包含虚拟机和复用同一硬件的系统。
- [CSV](results.csv) 的 `median_ns` 为每进程单位耗时的中位数，`latency4` 使用各进程 p99.9 的中位数。配对变化先逐轮计算 `100 × (候选 / 对照 − 1)` 再取中位数。`wins` 计严格更快的轮数，`mad` 以百分点给出同轮变化的中位绝对偏差。`ref2`、`ref3` 指明两个附加对照。各阶段独立计算。
- 在本目录运行 `python3 -B analyse.py` 核对归档、重建配对表。所需 Python 标准库脚本来自本目录及相邻的两次研究。各环境 `meta.json` 保存平台、编译器、二进制清单与检查摘要。[主批](scope.py)、[第二批](follow.py)、[动态库](native.py) 的原始记录均可复查。

### 从仓库根目录创建临时副本

以下为本次 macOS 的执行方式。需要支持 Rust 2024 的工具链、C 编译器以及 Miri 所需的组件。所有生成操作都在临时副本中进行。

```sh
set -e
exp="$PWD/benchmarks/experiments/ffi-scope-f5d8320"
work=$(mktemp -d)
git archive f5d8320 .cargo Cargo.toml Cargo.lock crates include checks \
  benchmarks/Cargo.toml benchmarks/Cargo.lock benchmarks/build.rs benchmarks/src \
  benchmarks/experiments/prefix benchmarks/experiments/tail-c/followup/windows \
  benchmarks/experiments/c-path-5434244/sweep.c \
  benchmarks/experiments/prefixless-a7e8a96 \
  benchmarks/experiments/growth-91f69b0 \
  benchmarks/experiments/lanes-220f712 | tar -x -C "$work"
cd "$work"
cp -R crates orig
cp benchmarks/experiments/c-path-5434244/sweep.c .
for prev in benchmarks/experiments/prefixless-a7e8a96 \
            benchmarks/experiments/growth-91f69b0 benchmarks/experiments/lanes-220f712
do
  cp "$prev"/*.py "$prev"/*.rs.in "$prev"/*.c .
done
cp "$exp"/*.py "$exp"/*.rs.in "$exp"/*.cmd .
export RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync Cargo.toml deps >deps.cfg
cat deps.cfg >> .cargo/config.toml
python3 -B compile_scope.py
python3 -B scope.py mac
python3 -B follow.py build
python3 -B follow.py mac
python3 -B follow.py mac-repeat
python3 -B extended.py mac
python3 -B both.py > mac/both.json
python3 -B native.py build
python3 -B native.py mac
python3 -B analyse.py mac
python3 -B isolate.py pages
cargo metadata --offline --format-version 1 >/dev/null
cargo test --workspace --offline --locked --no-fail-fast
python3 -B check_scope.py
```

Lima 使用 `lima`，跳过 macOS 独有的复测和 `both.py`。WSL2 使用 `wsl`，跳过这两项及 `extended.py`，补跑 `python3 -B rust_tail.py wsl`。PVE 在主批和补测分别复制 WSL2 对应的 bin 目录与脚本，固定客户端一并复制 `consumer`、`consumer.sha256`，用 `pve` 作参数运行相同测试。Windows 在相同源码副本中依次执行 `scope.cmd`、`python -B scope.py windows`、`extra.cmd`、`python -B follow.py windows`、`native.cmd`、`python -B native.py windows`。命令文件使用本机的 VS 2022 Community 及 radioconda 路径。

单平台重建 CSV 可给 `analyse.py` 传环境名。完整归档核验不带参数。原始测量文件以独占方式新建，重复测量时请使用新副本。
