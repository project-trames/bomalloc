# 独立 C 堆测试方法

[报告](README.md) · [逐项对比](tables.md) · [离线交互表](index.html)

## 比较范围

在相同平台内比较 [原实现 85e74f2](https://github.com/project-trames/bomalloc/tree/85e74f2cea6d333002e10ad7b9b17f6c3c809fb8) 和 [独立 C 堆 6855d41](https://github.com/project-trames/bomalloc/tree/6855d410c818b681e0d70516a16f7655ade76549)。两版使用相同驱动、依赖锁、编译器和 256 KiB 缓存借用上限。此后 [7a92075](https://github.com/project-trames/bomalloc/commit/7a92075200c7e7398da956c7407413cc9a12600c) 只调整了压力测试等待线程退出的方式。每条样本来自独立进程，默认调度。在同一物理机上，宿主与虚拟环境的性能测试分时进行。

| 平台与环境记录 | 处理器 | 逻辑 CPU | 主记录 | 配对动态库 | 加长复测 | 纯 Rust |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [macOS 27.0.1](mac/environment.json) | Apple M6 | 12 | [4,592](mac/samples.jsonl) | [96](mac/clients.jsonl) | [768](mac/repeat.jsonl) | [640](mac/rust.jsonl) |
| [Lima Linux ARM64](lima/environment.json) | 同一台 M6 | 6 | [4,736](lima/samples.jsonl) | [96](lima/clients.jsonl) | [768](lima/repeat.jsonl) | — |
| [Windows 11 GNU](windows/environment.json) | i7-12700K | 20 | [4,400](windows/samples.jsonl) | [96](windows/clients.jsonl) | [768](windows/repeat.jsonl) | [640](windows/rust.jsonl) |
| [Ubuntu 24.04 WSL2](wsl/environment.json) | 同一台 i7-12700K | 20 | [4,736](wsl/samples.jsonl) | [96](wsl/clients.jsonl) | [768](wsl/repeat.jsonl) | — |
| [PVE Linux 裸机](pve/environment.json) | Celeron J4105 | 4 | [4,736](pve/samples.jsonl) | [96](pve/clients.jsonl) | — | — |

Windows 初跑前约 524 条与查找编译器的进程有重叠。整轮排除，另跑全部 4,400 条，不按结果挑选样本。独立客户端和加长复测在两次主测试之间完成，二进制摘要与重跑一致。PVE 直接在宿主执行 WSL2 构建的同一套 Linux x86-64 二进制。其他虚拟机、后台进程、频率和异构核调度均可能干扰计时。

Windows 另在主测试完成后用同一组二进制[复测 768 条](windows-p/repeat.jsonl)，纯 Rust 模式再测 [640 条](windows-p/rust.jsonl)。[physical.py](physical.py) 复用 [affinity.py](../5434244/affinity.py) 的拓扑查询，根据 [EfficiencyClass 和 CoreIndex](windows-p/mask.json) 从 8 个性能核各选 1 个逻辑 CPU。只约束本次进程及其子进程，线程仍可在所选核心之间迁移。结果在 repeat.csv 中标为 `windows-p` 和 `windows-p-rust`，不计入主排名。

## 统计口径

- [主驱动](../5434244/matrix.py) 使用种子 5434244、规模 4，逐轮打乱场景并轮转实现顺序。八家各跑 46 项吞吐、2 项延迟、7 项内存，每项 8 轮。六家额外跑 [C 分配回调和 SQLite](../../src/bin/c-api.rs) 的 4 项吞吐，每项 6 轮。每平台共 3,664 条排名与资源记录。八家排名只看共同的 46 项，逐项表另列含 C 的 50 项统计。
- 对手为 mimalloc 3.7.3、tikv-jemallocator 0.8.0、snmalloc 0.7.6、rpmalloc 2.0.1、System、ferroc 8044048c 和 talc 5.2.0。ferroc、talc 与其余实现共用 Rust 负载和计时源码，单独编译，仅一个 bomalloc 成绩进入排名。talc 使用 TalcLock、RawSpinlock 和 GlobalAllocSource<System>。ferroc 在 Windows 使用[已有的 4 KiB 页和 winpthreads 适配](../6ea2fe3/windows/prepare.py)。两者没有同口径的 C 回调。
- 吞吐按进程墙钟时间除以操作数，取各轮中位数。多线程的 ns/op 反映总吞吐。尾延迟每 32 次采一次，在单个进程内合并线程后算分位数，再取跨进程中位数。计时粒度有限，零值表示计时器未跨刻度。内存为 RSS 或 Windows 工作集相对启动时的变化，idle 等待 200 ms。详见[负载定义](../../README.md)。
- `cache` 沿用旧驱动的组名，本轮对比整套实现改动。24 个配置各 8 对，共 384 条。`ffi` 比较新版同一源码打包时的 abort 和默认 unwind，4 个配置各 8 对，共 64 条。先后顺序交替。[配对表](paired.csv) 的百分比为每轮新版除以旧版减一后取中位数。内存直接相减，单位 MiB。基线为零的比率留空。较低轮数不计平手。
- [独立客户端](../../experiments/tail-c/probes/client.c) 两版都用 `cargo build-ffi`。[clients.py](clients.py) 用种子 122903，12 对轮换顺序，每个固定尺寸 800 万次，混合 4,194,304 次。混合负载维护 1,024 个槽位，请求 16、25、40、65、120、512、4,096、8,192 B。每次写首尾字节并校验。主表回调由基准工作区直接链接，使用 thin LTO、单代码生成单元与 abort，调用方式和代码布局均有区别。
- [加长复测](repeat.py) 逐轮换序，种子 122904，规模 16，12 个配置各 32 对。macOS 与 Windows 另用 [rust_only.py](rust_only.py) 在独立的 `rust-peers` 工作区只运行两个版本的 bomalloc，不启用 `ffi`，沿用其中 10 个 Rust 配置。保留 [Mac](mac/rust.json) 和 [Windows](windows/rust.json) 的二进制摘要。这组也只用于前后对照。`repeat.csv` 的 `mad_pp` 为逐轮百分比变化的绝对中位差，单位百分点。各组不能简单相加或据此证明零回退。
- [地址实验](../../experiments/span.py) 每项 12 轮。`spread` 在 64 段共 128 MiB 的工作集上改变地址跨度。`wide` 对四家申请连续空间，只写 128 个位置，Windows 限于 64 和 256 MiB。Linux 另测普通映射和 `MAP_NORESERVE`。保留拒绝状态，仅对成功样本统计耗时。

## 复核归档

在仓库根目录运行以下命令。需要 Python 3.9 或更新版本并保持断言开启。

```sh
cd benchmarks/results/c-pages-85e74f2
python3 -B rebuild.py
```

[重建脚本](rebuild.py) 复用 [原始校验](../5434244/audit.py) 和[渲染器](../5434244/publish.py)。核对文件 SHA-256、排程、轮数、操作量、校验和、分位数和地址状态，以及 PVE 和 WSL2 的二进制摘要。`samples.jsonl` 的 key 依次为分组、场景、线程参数、轮次、位置、实现。主数据保留原始换行。额外测试的 key 见各自脚本。`summary.csv` 只含主记录，额外结果分别见 [clients.csv](clients.csv) 和 [repeat.csv](repeat.csv)。

## 重跑

以下 Bash 命令在仓库根目录启动，使用独立的临时目录。依赖 rustc 1.101.0-nightly（nightly-2026-10-16）、C/C++20 工具链和 Python。新旧在相同路径顺序构建，保存旧二进制后再替换源码。`tar -m` 让 Cargo 看到源码变动。

```sh
set -eu
repo="$PWD"
report="$repo/benchmarks/results/c-pages-85e74f2"
work="$(mktemp -d)"
git archive 85e74f2 | tar -xf - -C "$work"
cp benchmarks/results/5434244/{matrix.py,affinity.py} "$work/"
cp "$report"/{build.sh,extra.sh,oldlib.sh,clients.py,repeat.py,portable.sh} "$work/"
cp "$report"/{win.cmd,winextra.py,oldlib.cmd,validate.cmd,physical.py,pure.cmd,rust_only.py} "$work/"
git archive --format=tar.gz 7a92075 crates include checks > "$work/new.tgz"
cd "$work"
export RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo vendor --locked --manifest-path benchmarks/Cargo.toml --sync benchmarks/rust-peers/Cargo.toml --sync Cargo.toml dep >vendor.cfg
cat vendor.cfg >>.cargo/config.toml
mkdir peers
python3 -B -c 'from benchmarks.run import prepare_peers,Path; prepare_peers(Path("archives"),Path("peers"))'
for rev in 85e74f2 6855d41; do git -C "$repo" archive --format=tar.gz "$rev" crates Cargo.toml Cargo.lock > "$rev.tgz"; done
if [ "$(uname -sm)" = "Linux x86_64" ]; then export CXXFLAGS=-mcx16; fi
bash build.sh
mkdir -p bin/old
cp benchmarks/target/release/{bomalloc-compare,c-api} bin/old/
bash oldlib.sh
tar -mxf new.tgz
bash build.sh
bash extra.sh
host=mac
python3 -B matrix.py "$host"
python3 -B clients.py "$host"
python3 -B repeat.py --run "$host"
```

Lima、WSL2 分别用 `lima` 和 `wsl`。PVE 复制 WSL2 的 bin、matrix.py、clients.py、benchmarks/run.py、benchmarks/lab.py、benchmarks/experiments/span.py，保持目录结构。运行 `python3 -B matrix.py pve` 和 `python3 -B clients.py pve`。Linux 的额外验证见 [portable.sh](portable.sh)。

Windows 在准备好 dep 和 peers 的旧版副本内执行。按本机安装目录调整各 cmd 的 PATH，使用 GNU Rust、MSYS2 MinGW64 GCC 16.2、mingw32-make 和原生 Python。脚本会在临时副本中适配 ferroc、系统库和计时器。原始运行还在 bin/abort 内保留了 ABI 验证程序。

```bat
call win.cmd base
call oldlib.cmd
tar -mxf new.tgz
call win.cmd
call validate.cmd
call win.cmd run
python -B clients.py windows
python -B repeat.py --run windows
python -B physical.py
call pure.cmd
```

macOS 纯 Rust 复测使用另一个空目录，复用已准备的依赖。在上面的 Bash 会话中继续运行以下命令。

```sh
pure="$(mktemp -d)"
git -C "$repo" archive 85e74f2 Cargo.toml Cargo.lock crates benchmarks/src benchmarks/rust-peers | tar -mx -C "$pure"
cp -R .cargo "$pure/"
ln -s "$work/dep" "$pure/dep"
cd "$pure"
for rev in 85e74f2 6855d41; do
  git -C "$repo" archive "$rev" crates | tar -mx
  cargo build --release --locked --manifest-path benchmarks/rust-peers/Cargo.toml --bin rust-peers
  cp benchmarks/rust-peers/target/release/rust-peers "$rev"
done
cd "$work"
python3 -B "$report/rust_only.py" "$pure"
```
