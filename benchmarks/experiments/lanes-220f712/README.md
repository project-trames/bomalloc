# 无前缀 C 分配的地址标记应该放在哪里 · 2026-12-29

**建议把标记限制在启用 C 接口的共享堆，继续以 `host` 做研究。** 这样独立 Arena 和单独构建的 Rust 分配器都能使用全部槽位。与 C 共用堆的 Rust 调用也要避开标记地址，每个 32 KiB 的 16 B 小对象区域少 8 个槽位。这个选择省去了对每次分配结果的检查，也不需要第二套池或全局地址表。

在五个环境里，`host` 的固定 64 B、混合小对象、混入 8 KiB 和批量分配相对正式版 **240 对全部更快**。四个新原型在 macOS 上各通过了原有工作区的 84 项测试，包括[上一轮](../growth-91f69b0/README.md)失败的连续布局断言。ARM64 混合回调、反复原地扩缩和大块分配仍有回退，建议保留正式版默认行为。

## 问题和候选

基线为 [220f712](https://github.com/project-trames/bomalloc/tree/220f71239fb0a0099afeefb9b08b792cad2ef0f4)。普通小块和页块在段内，可以先从 2 MiB 段头读档号。直映地址不保证存在对应段头，释放或查询时必须先识别它。上轮用 `地址 % 4096 == 16` 识别普通直映块，底层保持 4 KiB 对齐，用户地址在 16 B 前缀之后。核心里原本合法的一部分小对象起点恰好也满足这个条件。

| 变体 | 如何避免冲突 | 影响范围 |
| --- | --- | --- |
| `base` | 正式版始终有前缀 | 容量查询等于请求长度 |
| `bound` | 上轮在所有首次分配的小对象起点跳过标记 | 独立 Arena 也有空槽，原布局测试失败 |
| [lane](lanes.py) | C 无前缀对象最低按 32 B 对齐。普通带前缀的底层地址按 32 B 对齐，再加 16 B，观察地址的第 4 位 | 所有 Rust 槽位不变。C 请求 16 B 会拿到 32 B |
| [rare](collision.rs.in) | 只在 C 对象起点与标记重合时，按原布局交还位图，再按 32 B 对齐申请一次 | 所有 Rust 槽位不变。满区域可能反复发放相同的冲突起点 |
| [host](hosted.py) | 由段来源类型给出编译期常量，默认关闭。仅在启用 `ffi-tags` 的宿主堆上跳过标记 | 同一共享堆内的 C、Rust、线程缓存和临时回退使用相同布局 |
| [size](hosted.py) | 在 host 基础上让 `bo_malloc_usable_size` 只取档距或前缀长度 | 省去查询时对对齐上界的原子读取，`realloc` 仍恢复对齐 |

### 为什么按堆划分

Rust 可以把刚释放的槽位放进线程缓存，C 随后直接拿到它。只让 C 的首次分配跳过起点，无法覆盖 Rust 归还和跨线程复用。原型在 `SegmentSource` 上增加默认关闭的 `C_MARKER`，让租约的分配和补充路径都遵守同一规则。只在首次划出时跳过冲突位置，位图继续使用物理槽位编号。每 2048 个 16 B 起点保留 2040 个，损失 0.39%，部分其他档也会少量受影响。

临时副本由 `bomalloc-ffi` 依赖启用宿主的 `ffi-tags`。同一 Cargo 构建中共享这个宿主实例的 Rust 用户也受影响。测试证明普通 Rust 下的槽位布局恢复了。原型仍包含上一轮共用的段头元数据和页块更新代码，不能据此认定所有纯 Rust 构建都没有额外成本。正式化还需明确这个开关的边界，避免让通用核心承担不必要的 FFI 维护成本。

普通请求不超过 128 KiB 且对齐不超过 4096 B 时，候选交付整档可写容量。显式高对齐直映保留原有的段首窗口识别，池内带前缀的回退保留专用表项。容量可能大于原始请求长度。显式高对齐大块的性能仍未单独验收。

## 动态库结果

表中每格是 12 轮内相对同轮正式版的耗时变化中位数，**负值更快**。第一批比较 `base / bound / lane / rare`，第二批比较 `base / bound / host / size`，两批复用完全相同的两份对照二进制。跨批结果分别对各自的基线计算。

| 第二批 host · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 固定 64 B | −12.8 | −13.0 | −32.3 | −22.0 | −9.4 |
| 混合小对象 | −9.0 | −20.2 | −22.7 | −22.3 | −14.0 |
| 混入 8 KiB | −10.3 | −20.7 | −20.9 | −20.4 | −13.9 |
| 批量 64 B | −8.1 | −10.1 | −23.1 | −10.3 | −15.3 |
| 跨线程归还 | −11.0 | −7.0 | −14.3 | −7.0 | −8.0 |
| 混合并查询容量 | +3.7 | −9.3 | −10.8 | −5.7 | −13.6 |
| 连续扩缩并查询容量 | −1.8 | +2.4 | −0.5 | −1.3 | −3.1 |
| 连续扩缩不逐步查询 | −5.2 | −1.2 | −1.9 | −5.4 | −5.5 |

与同批的 `bound` 相比，`host` 在五个环境的混合分配变化均不超过 0.4%，批量分配也在 0.4% 以内。固定 64 B 在 WSL2 快了 8.9%，其余四个环境变化在 1.6% 以内。共享堆的分配规则相同，不能把这些差异直接归因于跳过的槽位。

| 第一批 C 端避让 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 混合小对象 · bound | −9.8 | −22.5 | −22.3 | −21.9 | −14.2 |
| 混合小对象 · lane | +0.2 | −10.3 | −15.4 | −15.3 | −10.8 |
| 混合小对象 · rare | +4.2 | −11.1 | −14.7 | −12.1 | −3.0 |
| 密集 16 B · bound | −13.9 | −12.7 | −18.9 | −18.4 | −36.2 |
| 密集 16 B · lane | −5.3 | −3.9 | −10.2 | −6.5 | −7.5 |
| 密集 16 B · rare | +75.5 | +67.0 | +70.3 | +61.9 | +34.9 |
| 均匀 1–256 B · bound | −11.9 | −17.8 | −26.5 | −25.3 | −20.3 |
| 均匀 1–256 B · lane | −17.7 | −23.7 | −26.4 | −27.9 | −20.4 |
| 均匀 1–256 B · rare | +48.3 | +26.2 | +0.7 | −0.5 | −9.1 |

`lane` 的实现最简单，分配和搬移式扩容都只需选择更强的内部对齐，继续记录真正请求的对齐。它在密集均匀尺寸中表现很好，Mac 的混合分配却只与正式版持平。若必须保住同一宿主堆内 Rust 的完整槽位布局，可以保留这一备选。建议放弃 `rare`。

## 只在冲突时换档为什么反而昂贵

[密集测试](dense.c)每批同时持有 65536 个对象，按固定置换释放，共八批。每次分别计时分配和释放，容量检查放在两个计时区间之间。下表容量为第一批的整批可写字节数，保留量为八次批末 `bo_reserved_bytes` 的最大值，各取进程中位数。五个环境的结果一致。保留量包含内部空间，不能直接当成驻留内存。

| 变体 | 全部 16 B 可写字节 | 保留 MiB | 均匀 1–256 B 可写字节 | 保留 MiB |
| --- | ---: | ---: | ---: | ---: |
| base | 1,048,576 | 4 | 8,416,015 | 12 |
| bound / host / size | 1,048,576 | 2 | 8,907,056 | 12 |
| lane | 2,097,152 | 4 | 9,432,288 | 10 |
| rare | 2,064,512 | 4 | 9,240,320 | 10 |

[逐次观察](mac/trace.jsonl)定位了 `rare` 的转折点。在最初 2048 次 16 B 请求里，只有从 0 计数的 1、257、513、769、1025、1281、1537、1793 这八次换到了 32 B。接下来的 **63488 次全部换档**，最终占 96.89%。[核心补充逻辑](../../../crates/bomalloc-core/src/arena.rs#L523)会先取原租约收到的归还位。冲突槽位被放回后，下一次又能拿到，因而无法自然转入下一个空区域。单次只重试一次也会在连续请求中反复付费。

密集测试还覆盖了 16、48、80、112、144、176 B 六个容易冲突的档位。均匀分布下 `lane` 虽然交付的容量更大，保留量反而更低。更少的尺寸档可能改善分布，这轮没有进一步分解原因。

## 单独移除容量查询的对齐读取

| 查询对照 · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 混合并查询 · host | +3.7 | −9.3 | −10.8 | −5.7 | −13.6 |
| 混合并查询 · size | −6.5 | −15.8 | −17.2 | −7.5 | −14.1 |
| 连续扩缩并查询 · size | −5.4 | +1.8 | −0.4 | −5.3 | −4.7 |
| 固定 64 B · size | −12.9 | −12.3 | −32.6 | −15.3 | −9.2 |

`size` 在混合并查询时相对 `host` 赢了 53/60 对，五个环境的配对耗时分别下降 9.2%、7.1%、7.1%、1.0%、0.6%。然而 WSL2 固定 64 B 热循环相对 `host` 慢了 9.2%，12 轮均慢。该循环不调用容量查询。

[固定 CPU 复核](pinned.json)在 WSL2 逻辑 CPU 0 上以原二进制补测 192 个进程。固定 64 B 的正式版、`host`、`size` 分别为 7.23、5.48、6.18 ns。配对比较中 `size` 比正式版快 13.9%，比 `host` 慢 13.5%，两组均为 12/12 同方向。相对 `host`，混合、混合加查询、连续扩缩加查询分别快 1.3%、4.0%、5.1%。

用 `llvm-objdump` 对比 WSL2 两个动态库，排除目标地址、RIP 相对位移和注释后，`bo_free` 与 `bo_malloc` 合计 178 条指令相同。入口偏移从 `0x1e6e0 / 0x1e840` 变为 `0x1e6c0 / 0x1e820`。代码布局是后续检查方向，尚未确认因果。建议容量查询的改动独立评估。

## 剩余回退

| 第二批 host · % | macOS ARM64 | Lima ARM64 | Windows x64 | WSL2 x64 | PVE x64 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 32→8→32 KiB | +12.8 | +11.3 | +12.0 | +7.0 | +14.5 |
| 128→32→128 KiB | +12.0 | +14.8 | +11.4 | +7.5 | +16.3 |
| 1 MiB + 1 B | +4.6 | +6.2 | +2.6 | +2.3 | +13.5 |
| 24 MiB | +18.0 | +15.4 | +2.5 | +7.2 | +15.5 |
| 64 MiB − 16 B | −2.0 | +3.7 | +5.8 | +0.6 | +7.7 |
| C 混合回调 | +7.1 | +4.4 | — | −11.5 | −21.1 |
| C 扩缩回调 | −0.5 | −2.2 | — | +2.4 | +1.2 |
| SQLite | −0.8 | +0.9 | — | +0.6 | +0.6 |
| Rust 单线程热分配 | −1.2 | −0.1 | — | −0.1 | +0.9 |
| Rust 混合 ×4 | −2.1 | +0.5 | — | −1.1 | −0.9 |
| Rust 小对象随机 ×4 | −1.5 | +1.9 | — | −0.1 | +3.8 |
| Rust p99.9 ×4 | −6.9 | −5.3 | — | −5.1 | −11.1 |

每轮两种页块往返都 100% 原地成功，额外开销仍在。64 MiB − 16 B 处所有变体在归还后仍保留 67112960 B，超过 64 MiB 后均为零，缓存边界未再次失效。24 MiB 复用、ARM64 混合回调仍慢。Rust p99.9 本轮中位数下降，但每个环境只赢了 7 或 8 轮，尚不足以确认改善。Windows 原生只测外部 C 客户端，横线表示未测。回调、Rust 和 SQLite 使用仓库基准的 scale 2。

## 正确性与复测

- `lane`、`rare`、`host`、`size` 各自在 Mac 上通过了未经改动的工作区测试 84/84，包括全部 49 个尺寸档的乱序归还。旧对照 `bound` 的已知布局失败仍记录在[上一轮](../growth-91f69b0/README.md)。
- [独立 Rust 检查](check_modes.py)实测未启用 C 功能时，两个连续 16 B 对象的地址差为 16 B。[混用检查](shared.rs.in)先归还第二个 Rust 对象，再用 C 分配或缩小对象并重新发放 Rust 对象，核对地址、容量和内容。混用堆的首两个 Rust 对象间距在 `host / size` 为 32 B，在 `lane / rare` 为 16 B。
- 每个新原型通过四项 Miri 定向检查，包括上一轮的页块复用、扩缩失败、对齐和邻居效应。宿主整数转指针路径仍触发警告，不能据此证明全部指针来源或并发访问都正确。
- 五个环境计时前均验证动态加载、跨线程、容量、零填充、阻塞扩容、显式对齐和边界。与上轮相同，[临时 C 客户端](prepare.py)对候选把精确请求长度断言改为容量下界，并独立核对合法尺寸档。正式版 C 接口未变。使用容量代替请求长度仍需兼容性评审。

## 原始记录和操作步骤

两批各 5904 个进程，加上 WSL2 固定 CPU 补测，总计 **12000 条计时记录**。Lima 与 Mac 共享一台机器，WSL2 与 Windows 共享另一台，PVE 裸机使用与 WSL2 相同的 Linux x64 二进制。首轮预跑发现 1 B 请求的末字节校验会覆盖首字节，已修正测试程序，受影响的预跑全部排除。计时方法和其他场景见[前一轮说明](../growth-91f69b0/README.md)。

[汇总 CSV](results.csv) · [矩阵](bench.py) · [第二批](repeat.py) · [审计](audit_lanes.py) · [固定 CPU 补测](pinned.py) · [轨迹复现](trace.py)

| 环境 | 第一批 | 第二批 |
| --- | --- | --- |
| mac | [清单](mac/meta.json) · [1248 条](mac/samples.jsonl) | [清单](repeat/mac/meta.json) · [1248 条](repeat/mac/samples.jsonl) |
| lima | [清单](lima/meta.json) · [1248 条](lima/samples.jsonl) | [清单](repeat/lima/meta.json) · [1248 条](repeat/lima/samples.jsonl) |
| windows | [清单](windows/meta.json) · [912 条](windows/samples.jsonl) | [清单](repeat/windows/meta.json) · [912 条](repeat/windows/samples.jsonl) |
| wsl | [清单](wsl/meta.json) · [1248 条](wsl/samples.jsonl) | [清单](repeat/wsl/meta.json) · [1248 条](repeat/wsl/samples.jsonl) |
| pve | [清单](pve/meta.json) · [1248 条](pve/samples.jsonl) | [清单](repeat/pve/meta.json) · [1248 条](repeat/pve/samples.jsonl) |

在本目录执行 `python3 -B audit_lanes.py` 校验十份数据的 SHA-256、轮次顺序、记录中的操作数与校验和、延迟分位数顺序和二进制清单，并重建 CSV。执行 `python3 -B pinned.py` 复核 WSL2 补测。二者通过相邻目录复用上一轮的标准库脚本，不需要构建分配器。

每轮随机化场景并轮换四个版本的顺序。CSV 的 `median_ns` 是每操作耗时中位数，`latency4` 记录四线程 p99.9。`wins_*` 为严格更快的配对数，`mad_*_pp` 为配对百分比变化的绝对中位差，单位是百分点。`lane_or_host` 在第一批指 `lane`，第二批指 `host`。密集测试的 `requested / first / last` 为每批请求总量、首批和末批可写字节数，`capacity_sum` 为八批合计，`reserved` 为八个批末的最大保留量。

使用指定 Rust nightly、C 工具链和 Python 3，从仓库根目录创建一次性副本。下例适用于 macOS，Linux 使用对应环境名。脚本在临时副本内改写 crates，避免在真实工作树里执行。

```sh
set -eu
exp="$PWD/benchmarks/experiments/lanes-220f712"
work=$(mktemp -d)
git archive 220f712 .cargo Cargo.toml Cargo.lock crates include checks \
  benchmarks/Cargo.toml benchmarks/Cargo.lock benchmarks/build.rs benchmarks/src \
  benchmarks/experiments/prefix benchmarks/experiments/tail-c/followup/windows \
  benchmarks/experiments/c-path-5434244/sweep.c \
  benchmarks/experiments/prefixless-a7e8a96 \
  benchmarks/experiments/growth-91f69b0 | tar -x -C "$work"
cd "$work"
cp -R crates orig
cp benchmarks/experiments/c-path-5434244/sweep.c .
for prev in benchmarks/experiments/prefixless-a7e8a96 benchmarks/experiments/growth-91f69b0
do
  cp "$prev"/*.py "$prev"/*.rs.in "$prev"/*.c .
done
cp "$exp"/*.py "$exp"/*.rs.in "$exp"/*.c "$exp"/*.cmd .
export RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync Cargo.toml deps >deps.cfg
cat deps.cfg >> .cargo/config.toml
python3 -B prepare.py
python3 -B bench.py mac
python3 -B hosted.py
python3 -B repeat.py mac
python3 -B audit_lanes.py mac
python3 -B trace.py
```

两次构建都加 `--native` 可以只编译动态库和外部 C 测试。在 Windows 准备同样的副本，依次执行 `lanes.cmd`、`python -B bench.py windows`、`hosted.cmd`、`python -B repeat.py windows`。命令文件使用本次环境中的 Visual Studio 2022 Community 与 radioconda，可在其他已配置的 MSVC x64 终端直接运行对应 Python 脚本。PVE 使用 WSL2 每批的 bin 目录，在本机执行相同的矩阵。WSL2 在两批完成后执行 `python3 -B pinned.py --run`。

在临时副本中用原始工作区测试验证四个原型。最后一项需要已准备好 Miri、rust-src 和对应工具链的 Miri sysroot。

```sh
for m in lane rare
do
  python3 -B lanes.py "$m"
  cargo test --workspace --offline --locked --no-fail-fast
done
python3 -B lanes.py base
for m in host size
do
  python3 -B hosted.py "$m"
  cargo test --workspace --offline --locked --no-fail-fast
done
python3 -B hosted.py base
python3 -B check_modes.py
diff -qr orig crates
```
