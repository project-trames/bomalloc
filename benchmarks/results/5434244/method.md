# 方法和复核

[报告](README.md) · [逐项结果](tables.md) · [离线交互表](index.html)

## 样本如何产生

源码为 [5434244](https://github.com/project-trames/bomalloc/tree/54342441aa0d752576a7650d9aeae3e7c200fa9d)。用同一版驱动、相同规模与输入对比。每台机器同一时刻只跑一个测试进程。两个工作区共用 [work.rs](../../src/work.rs)、[traffic.rs](../../src/traffic.rs)、[measure.rs](../../src/measure.rs)、[memory.rs](../../src/memory.rs) 和应用源码。二进制的链接内容和代码布局可能不同。只有一份 bomalloc 成绩进入主表。每个平台内轮转出场位置，跨平台不合成一个速度分数。

- [matrix.py](matrix.py) 使用种子 5434244，每个配置先随机排列分配器，每轮移动一个位置，每轮重排配置。规模为 4。八家公共部分有 46 个吞吐、2 个延迟和 7 个内存配置，各跑 8 轮。六家的 C 与 SQLite 有 4 个吞吐配置，各跑 6 轮。合计每平台 3,664 条。吞吐以一次进程的墙钟时间除以操作总数。不同场景的操作含义见[负载定义](../../README.md)。
- 使用 mimalloc 3.7.3、tikv-jemallocator 0.8.0、snmalloc 0.7.6、rpmalloc 2.0.1、Rust System、ferroc 8044048c 和 talc 5.2.0。talc 为单个 TalcLock、RawSpinlock 和 GlobalAllocSource<System> 的组合。多线程结果只适用于这种配置。Windows 的 ferroc 使用[已有适配](../6ea2fe3/windows/prepare.py)，校验 4 KiB 系统页并使用 winpthreads。C 家族和 SQLite 经[现有回调适配](../../src/bin/c-api.rs)运行，ferroc 和 talc 没有同口径适配，表中留空。
- latency 每 32 次抽一次。计时包含释放旧块、申请、写首尾和更新槽位。每个线程采集 16,384 个样本，每个进程合并线程后计算分位数，再取各进程分位数的中位数。包含冷启动阶段，固定采样相位。计时器粒度和调度会改变尾部，尤其在 Windows。p50 为零表示计时器未观察到跨刻度变化。若任一对照轮分母为零，该项配对百分比留空。内存记录 RSS 或工作集相对初始值的变化，idle 等待 200 ms，trimmed 使用该实现提供的回收方式，不能把 RSS 差值当成元数据字节数。macOS 原始记录另存物理 footprint。
- 24 个配置对比缓存改动，每个版本 8 次，共 384 条。对照把当前源码的 arena.rs、segment.rs 换成 3dccc3a 版本，这两个文件与 v0.4.0 对应源码一致。保留现行工具链、清单和依赖，隔离分配逻辑变化。对照组独立计时，不混入排名。256 KiB 是每线程从原有 2 MiB 储备中允许小对象合计借用的上限。
- [独立 C 客户端](../../experiments/tail-c/probes/client.c) 运行 64 次，比较普通 release 的 unwind 和 cargo build-ffi 的 abort 动态库。混合请求为 1,024 个槽位，固定请求为 16、64、256 B。基准工作区本身已经设置 abort，主表无法回答打包的影响。这里没有测静态链接、异常路径或崩溃恢复。
- 每组配对的先后顺序交替。[paired.csv](paired.csv) 的百分比是逐轮计算新版除以对照减一，再取中位数，内存直接相减。lower_rounds 是新版数值较低的轮数。8 轮适合发现值得复查的差异，无法排除二进制布局、系统负载、频率和核调度的影响。5% 仅作阅读辅助。
- [地址实验](../../experiments/span.py) 沿用 12 轮的独立计划。wide 比较原驱动支持的四家，连续申请 64 MiB 至 64 GiB，Windows 限于 64 和 256 MiB 以控制提交量。每次写入 128 个离散位置，周期不含读回。spread 用 bomalloc 在 64 段共 128 MiB 有效区域测四种跨度，最大 1 TiB。policy 是 Linux 的普通与 MAP_NORESERVE 直接映射。地址跨度和稀疏申请均不等同于全量写入。失败样本保留状态，只对成功记录算中位数。
- 每份 environment.json 保存计时起止、编译器、测试二进制及原始记录的 SHA-256。samples.jsonl 的 key 依次为分组、场景、线程参数、轮次、位置、实现或模式。地址组第三列为占位值 1，实际并发参数见记录内容。各组原始文件均保留本机换行。summary.csv 的 MAD 为各轮数值与中位数之差绝对值的中位数，与该行指标同单位。

## 复核已存结果

在仓库根目录运行以下命令，使用 Python 3.9 或更新版本并保持断言开启。脚本检查文件摘要、完整顺序、操作数、应用和 C 校验和、内存负载、分位数顺序和地址样本。WSL2 与 PVE 的二进制摘要还必须完全一致。

```sh
cd benchmarks/results/5434244
python3 audit.py
python3 publish.py
```

## 重新采集

在一次性副本内构建。下列命令假定从包含本报告的仓库根目录启动，副本仅用于实验。测试时不并行运行同一物理机上的另一环境。

```sh
set -eu
work=$(mktemp -d)
git archive 5434244 | tar -xf - -C "$work"
cp benchmarks/results/5434244/{matrix.py,build.sh,extra.sh,win.cmd,winextra.py} "$work/"
git show 3dccc3a:crates/bomalloc-core/src/segment.rs >"$work/old.rs"
git show 3dccc3a:crates/bomalloc-core/src/arena.rs >"$work/old-arena.rs"
cd "$work"
export RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync benchmarks/rust-peers/Cargo.toml --sync Cargo.toml dep >vendor.cfg
cat vendor.cfg >>.cargo/config.toml
mkdir peers
python3 -c 'from benchmarks.run import prepare_peers,Path; prepare_peers(Path("archives"),Path("peers"))'
if [ "$(uname -sm)" = "Linux x86_64" ]; then export CXXFLAGS=-mcx16; fi
bash build.sh
bash extra.sh
python3 matrix.py mac
```

替换末行目录为对应平台名称。WSL2 在 Ubuntu 24.04 的 Linux 文件系统内构建。向 PVE 复制 bin、matrix.py 和 benchmarks 下的 run.py、lab.py、experiments/span.py，保留目录结构。PVE 直接执行 python3 matrix.py pve。Windows 使用准备好 dep、peers 和对照源码的独立副本，安装相同日期的 GNU Rust，以及 MSYS2 MinGW64 GCC、mingw32-make、MSYS sh 和 Python。根据本地安装位置调整 [win.cmd](win.cmd) 开头的 PATH，先运行 win.cmd，成功后运行 win.cmd run。脚本沿用 [link.py](../6ea2fe3/windows/link.py) 的系统库链接和 [adapt.py](../../experiments/tail-c/followup/windows/adapt.py) 的计时器替换。

## Windows 调度复测

[affinity.py](affinity.py) 在统一矩阵结束后复用相同的二进制，先比对哈希。默认掩码和每颗高性能物理核各取一个逻辑处理器的掩码，用 GetSystemCpuSetInformation 的 EfficiencyClass 和 CoreIndex 选择。仅约束本轮父进程及继承掩码的子进程，线程可在所选核之间迁移。24 轮，每轮打乱五个配置的顺序，再随机打乱两种掩码与三个实现的六个组合。旧版、新版和 rpmalloc 都复测。原始数据首行记录拓扑与掩码，其余各行的 key 依次为负载、线程数、轮次、掩码、实现。结果不进入主表。

Windows 原生测试目录内沿用 win.cmd 的 PATH，执行 python affinity.py。将 sensitivity.jsonl 保存在报告目录，运行 python3 sensitivity.py 复核并生成 [CSV](sensitivity.csv)。

## 构建和机器

全部使用 rustc 1.101.0-nightly (4ebd25825 2026-10-15)，工具链日期 2026-10-16。基准为 release、thin LTO、单个代码生成单元。Linux 和 Windows x86-64 的 snmalloc 使用 -mcx16。未更改宿主大页、交换或内存超额承诺策略。

| 系统 | 处理器 | 逻辑 CPU | 页大小 | Linux overcommit_memory | 记录数 |
| --- | --- | ---: | ---: | ---: | ---: |
| [macOS 27.0.1](mac/environment.json) | Apple M6 | 12 | 16 KiB | — | [4,592](mac/samples.jsonl) |
| [Lima Linux ARM64](lima/environment.json) | 同一台 M6 | 6 | 4 KiB | 0 | [4,736](lima/samples.jsonl) |
| [Windows 11 26300](windows/environment.json) | i7-12700K | 20 | 4 KiB | — | [4,400](windows/samples.jsonl) |
| [Ubuntu 24.04 WSL2](wsl/environment.json) | 同一台 i7-12700K | 20 | 4 KiB | 1 | [4,736](wsl/samples.jsonl) |
| [Linux PVE 裸机](pve/environment.json) | Celeron J4105 | 4 | 4 KiB | 0 | [4,736](pve/samples.jsonl) |

Lima 可见约 7.7 GiB RAM，WSL2 约 31.2 GiB，PVE 约 7.6 GiB。PVE 直接在宿主运行，仍有其他虚拟机负载。Windows 使用 GNU 目标与 MinGW64 GCC 16.2.0，Linux 构建使用 G++ 13.3.0。Windows Python 的 platform.platform() 按 NT 内核报告 10.0.26300。两台虚拟环境分别与同一宿主上的原生测试分时运行。所有主表均使用系统默认调度。
