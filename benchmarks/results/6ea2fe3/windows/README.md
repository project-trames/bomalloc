# Windows 11 x86-64 · bomalloc 0.1.0 候选版

[三平台交互表](../index.html) · [ARM64 报告](../README.md) · [负载定义](../../../README.md)

**在 i7-12700K 上，bomalloc 在六家对照的 46 个吞吐配置中有 30 项耗时最低，27 项比次快的吞吐高出 5% 以上。** 混合分配和线程间交接表现突出。小块固定尺寸循环、批量分配和树节点分配仍由 mimalloc 领先。对延迟敏感的应用需要单独考虑 p99.9。

共 3,456 条进程记录，均通过来源、完整性和顺序校验。四组对照分开排名，保留未舍入中位数，最低含并列。延迟和工作集不计入吞吐。

| 组别与明细 | 记录数 | 吞吐最低耗时项 | 耗时距最低 ≤5% | 数据 |
| --- | ---: | ---: | ---: | --- |
| [六家常规](six/README.md) | 1,980 | 30/46 | 32/46 | [CSV](six/raw.csv) |
| [Rust 常规](rust/README.md) | 918 | 28/42 | 29/42 | [CSV](rust/raw.csv) |
| [六家扩缩容](growth/README.md) | 180 | 3/5 | 4/5 | [CSV](growth/raw.csv) |
| [Rust 扩缩容](rust-growth/README.md) | 90 | 2/5 | 3/5 | [CSV](rust-growth/raw.csv) |
| [地址跨度和连续申请](span.txt) | 288 | — | — | [JSONL](span/samples.jsonl) |

## 常规吞吐逐一比较

| 对手 | bomalloc 领先 | 接近 | 落后 |
| --- | ---: | ---: | ---: |
| mimalloc | 29 | 6 | 11 |
| jemalloc | 41 | 2 | 3 |
| snmalloc | 45 | 1 | 0 |
| rpmalloc | 43 | 1 | 2 |
| Windows System | 46 | 0 | 0 |
| ferroc（适配版） | 28 | 4 | 10 |
| talc | 40 | 0 | 2 |

## 关键结果

下表为六家对照中每个操作的墙钟耗时，单位 ns，多线程按所有线程的操作总数计。最快对手按行选取。

| 场景 × 线程 | bomalloc | 最快对手 | 对手耗时 |
| --- | ---: | --- | ---: |
| mixed × 1 | 7.55 | rpmalloc | 17.25 |
| mixed × 2 | 4.19 | rpmalloc | 8.85 |
| mixed × 4 | 2.45 | rpmalloc | 4.92 |
| mixed × 8 | 1.85 | rpmalloc | 3.10 |
| bulk × 4 | 4.11 | mimalloc | 1.42 |
| medium-random × 4 | 261.81 | rpmalloc | 223.29 |
| handoff × 2 | 7.46 | jemalloc | 14.13 |
| ring × 4 | 6.88 | jemalloc | 8.16 |
| tree × 4 | 2.45 | mimalloc | 1.58 |
| messages × 5 | 83.94 | jemalloc | 115.24 |
| c-hot × 1 | 6.72 | mimalloc | 2.77 |
| c-mixed × 1 | 7.32 | mimalloc | 9.26 |
| c-resize × 1 | 74.12 | mimalloc | 120.48 |
| SQLite × 1 | 1174.11 | snmalloc | 1189.21 |

四线程 mixed 吞吐为 mimalloc 的 2.77 倍、rpmalloc 的 2.01 倍。bomalloc 在该项的相对中位绝对偏差为 10.5%。SQLite 只领先约 1.3%，按接近处理。Rust 组的四线程 mixed 分别为 bomalloc 2.21、ferroc 4.39、talc 144.32 ns/op，talc 使用共享自旋锁。ferroc 在四线程树节点分配中以 1.45 ns/op 领先 bomalloc 的 2.75 ns/op。

**尾延迟。** 在四线程混合替换中每 32 次采样一次，bomalloc 的 p99.9 为 1,000 ns，mimalloc 为 1,100 ns，jemalloc 为 1,700 ns，snmalloc 和 rpmalloc 均为 300 ns。后两者在此项明显占优。

**扩缩容。** 六家对照中，256 个对象交错调整时，每个对象完整生命周期耗时 1,161.17 ns，吞吐比第二名 mimalloc 高约 23%。单对象缩小再恢复需要 33.67 ns，慢于 rpmalloc 的 14.07 ns。

**工作集。** large-wave 释放 256 MiB 后空闲 200 ms，bomalloc 增量为 30.34 MiB，低于 mimalloc 的 258.58 MiB，高于 jemalloc 的 9.07 MiB，显式回收后降至 0.03 MiB。

## 大地址范围

保持预触碰 128 MiB 不变。每项 12 轮，四线程归还与原线程复用的中位耗时如下，单位 ns/对象。

| 对象 | 128 MiB | 4 GiB | 64 GiB | 1 TiB |
| --- | ---: | ---: | ---: | ---: |
| 64 B | 8.00 | 8.22 | 8.12 | 8.22 |
| 4 KiB | 48.56 | 48.15 | 46.96 | 48.70 |
| 128 KiB | 97.81 | 100.57 | 100.83 | 104.58 |
| 1 MiB | 258.59 | 387.50 | 296.09 | 345.31 |

64 B 和 4 KiB 的首尾差距均在 3% 以内。1 MiB 对象首尾耗时上升约 34%，中间各点波动较大，4 GiB 跨度下相对中位绝对偏差达到 26.61%。按仓库的 Windows 提交内存限制，单笔连续申请只测 64 和 256 MiB，均完成。1 TiB 指地址跨度。Linux THP 实验不适用于 Windows。

## 环境和复现

2026-12-24，Windows 11 x86-64 真机，Intel Core i7-12700K，20 个逻辑 CPU，4 KiB 系统页。使用原生 Python 3.13.11 和 WinLibs GCC 16.2.0 r3（x86-64、UCRT、POSIX、SEH），MSYS2 提供 shell 和构建工具。六家与跨度用 stable 1.101.0，Rust 同行用 1.103.0-nightly（9431e4e32），均为 x86_64-pc-windows-gnu。各批次顺序运行。未固定核心，混合架构 CPU 的调度可能影响结果。

以 [6ea2fe3](https://github.com/project-trames/bomalloc/tree/6ea2fe37de38dbb4e8ade599a86007eade95abe7) 的 LF 源码副本运行。bomalloc、负载和计时逻辑原样保留。每组使用独立进程，规模系数 4，种子 1729，六轮平衡顺序。按单位耗时中位数比较，吞吐比为对手耗时除以 bomalloc 耗时。差异在 5% 内按接近处理，分档不代表统计显著性。内存表的 RSS 在 Windows 表示相对基线的进程工作集，不能直接等同于提交量。受硬件和编译器差异影响，跨平台主要比较各自平台内的排名。

复现时将 [prepare.py](prepare.py)、[link.py](link.py) 和 [rust-growth.py](../rust-growth.py) 复制到全新的源码副本根目录。将 MinGW bin 及 MSYS2 usr/bin 加到 PATH，确保原生 Python、tar 和 curl 可用。以下命令在 cmd 中依次运行，任一步失败即停止。

- Rust 对照先运行。[prepare.py](prepare.py) 复制固定提交的 ferroc，在校验系统页大小后以 4096 替换 Unix sysconf 查询，将 pthread 键和析构器接口绑定到 MinGW winpthreads。沿用原来的堆和回收算法。Rust 测试工作区补充工作集查询需要的 windows-sys，使用本地 ferroc 路径。此结果仅代表这个 Windows 适配版本。归档附带[适配后清单](rust-input/Cargo.toml)和[锁文件](rust-input/Cargo.lock)。
- 随后运行 [link.py](link.py)，只为扩展组加入 snmalloc 所需的 bcrypt 和 rpmalloc 所需的 advapi32。snmalloc C++ 编译启用 -mcx16。构建脚本计入来源哈希，因此两组应按此顺序校验。跨度测试未启用扩展组。
- 各组 environment.json 保存二进制和原始记录摘要。Rust 来源摘要覆盖测试驱动、工作区和清单，外部依赖的适配另见 prepare.py。保留跨度原始 JSONL 的 Windows 换行，以便逐字节复核。

```bat
set PYTHONUTF8=1
set CC=gcc
set CXX=g++
set BOMALLOC_BENCH_TARGET=%CD%\t
set RUSTUP_TOOLCHAIN=nightly-2026-12-24-x86_64-pc-windows-gnu
mkdir .cargo
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync benchmarks/rust-peers/Cargo.toml dep >.cargo/config.toml
python prepare.py
cargo build --offline --bins --release --manifest-path benchmarks/rust-peers/Cargo.toml
python -B benchmarks/rust-peers/trial.py results/rust
python -B rust-growth.py results/rust-growth
set RUSTUP_TOOLCHAIN=1.101.0-x86_64-pc-windows-gnu
set CXXFLAGS=-mcx16
python link.py
python -B benchmarks/run.py results/six --extended --rounds 6 --scale 4
python -B benchmarks/run.py results/growth --extended --rounds 6 --scale 4 --cases resize resize-8 resize-64 resize-256 regrow
python -B benchmarks/experiments/span.py results/span --rounds 12 --verify-source >results/span.txt
```
