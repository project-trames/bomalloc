# 复测方法与数据索引

[返回结论](README.md) · [逐场景配对表](comparison.csv) · [数据摘要](sha256.json)

本目录下执行 `python3 -B check.py`，使用带断言的 Python 3.11 或更高版本，不调用编译器或被测程序。它核对归档摘要、调度、可用的操作数及校验和、跨批次复用的程序指纹，并把 [analyze.py](analyze.py) 的输出与 comparison.csv 逐行比较。随机日程使用 Python 标准库。若要展开其他表，分别运行 repeat.py、guards.py、cache/diagnose.py、cache/debt/replay.py、mac-control/analyze.py 和 mac-control/mixed.py。Windows 禁止内联对照用 `python3 -B windows/noinline.py check windows/noinline.csv`。

## 环境和完成的批次

| 环境 | 初测 1,632 行 | 限额 594 行 | 额外双基线 | 附加检查 |
| --- | --- | --- | --- | --- |
| Windows 11 x86-64，i7-12700K，20 逻辑 CPU | [样本](windows/samples.csv) | [新序列](windows/limited.csv) | [936 行](windows/repeat.csv) | [324 行](windows/guards.csv) · [禁止内联 792 行](windows/noinline.csv) |
| Linux 6.14.8-2-pve x86-64，Celeron J4105，4 核 | [样本](linux-x64/samples.csv) | [新序列](linux-x64/limited.csv) | [468 行](linux-x64/repeat.csv) | [324 行](linux-x64/guards.csv) |
| macOS ARM64，Apple M6，12 逻辑 CPU | [样本](macos/samples.csv) | [新序列](macos/limited.csv) | [216 行](macos/repeat.csv) | [原工程和动态库 1,980 行](mac-control/trial.csv) · [混合构建对照 432 行](mac-control/mixed.csv) |
| Lima Linux 7.0.0-44-generic ARM64，6 vCPU | [样本](linux-arm64/samples.csv) | [新序列](linux-arm64/limited.csv) | [216 行](linux-arm64/repeat.csv) | 与 macOS 共用 M6，分时测量 |

合计 14,592 条正式进程记录，含驻留试验。另有不计时的 [504 个](cache/diagnose.csv)和 [984 个](cache/debt/replay.csv)观察点。每个环境先跑 70 项冒烟检查，不计入比较。裸机一次追加实验把 medium 场景误指向只生成了 C 程序的目录，启动报错，弃用整个未完成批次的 13 条记录，修正后从头执行 468 条完整日程。没有按速度筛除轮次。

四端 rustc 1.101.0-nightly (4ebd25825)，Release。Windows 采用 MSVC，详细版本、QPC 等价适配和构建核验见 [Windows 记录](windows/README.md)。两端 ARM64 沿用各自原生工具链。Linux x86-64 已用 systemd-detect-virt 确认为裸机。机器未装 Rust，因此在 Mac 上以同版 Rust 的 x86_64-unknown-linux-gnu 目标、Apple Clang 和 rust-lld 交叉构建，使用该裸机对应的 glibc、GCC 14 链接文件和头文件。程序在物理主机本地目录执行，使用该机动态加载器。核对 ldd，原版和 once 均通过仓库的 ABI、动态加载及跨线程检查。debt256 在 macOS、Linux ARM64、Linux x86-64 上均通过 11 项 buffer 测试。Windows 执行了 C ABI、动态加载和基准自检。未重跑完整发版验收。

没有隔离 CPU，未修改频率或主机服务。PVE 的 CPU governor 为 performance，正式试验前后 1 分钟负载均值从 2.82 到 4.43，追加批次也存在波动。四核全部繁忙时对调度敏感。Windows 使用混合架构处理器，未指定核心类型。时间足够短的场景会被计时分辨率和二进制布局影响。绝对数值只在各环境同一批内比较。

## 一行记录表示什么

- [run.py](run.py) 固定场景、线程数和规模，每个变体独立进程，主项两批各 16 轮。每个完整轮换周期随机确定顺序，再循环移动位置。四线程 mixed 与 latency 分别用 worker 0–3、4–7，两批覆盖 32 个采样相位。对照项共 16 轮，dense 共 8 轮。
- [limited.py](limited.py) 每 6 轮跑遍三个变体的全部六种执行顺序。主项 24 轮，混合负载起点为 8 + 4 × 零基轮号。每线程规模 4、524,288 次替换。四线程 24 轮共用 96 条不同请求序列，取 24 个采样相位。前 24 条序列也用于独立计数，另 72 条未用于选择借款上限。对照项 12 轮，驻留项 6 轮。两个批次使用相同的 base 和 lend 产物，核对哈希。
- latency 每 32 次记录一次，用一个进程合并四线程的 65,536 个样本计算 p99.9。steady 单独起进程，每线程跳过前 16,384 次后再测，合计 63,488 个样本。计时区间、工作负载见 [work.rs](../../../src/work.rs)。两窗口相互独立，不能逐点相减。500 和 1000 列是合并全部轮次后每百万样本中 ≥500 ns 和 ≥1 µs 的频率。
- [traffic.rs](../../../src/traffic.rs) 中的 remote、shuffled 在计时前分配并触碰 64 B 对象，计时段由四个新线程释放。shuffled 先对对象做全局洗牌。dense 使用[原有驻留探针](../probes/retention.rs.in)。进程保留量 reserved 在 flush 前读取，归还后断言为零。
- client 是独立程序直接调用动态库。64 参数表示 800 万次申请、写首尾、读取、立即释放。0 表示 1,024 个槽的混合替换。burst 是分批申请、按序释放，次数及触碰方式见 [C 驱动](../probes/burst.c)。c-hot、c-mixed、c-resize 和 SQLite 均走 [Rust 适配器和 SQLite 方法表](../../../src/bin/c-api.rs)。C 入口和缓存策略分开构建。
- [repeat.py](repeat.py) 和 [guards.py](guards.py) 每轮用两个相同的基线进程 A、A′ 和一个候选 B。六轮内平衡所有位置，按 B / √(A × A′) 统计，另列 A′ / A。Windows 同一客户端复制后只换 DLL。macOS 交错复核见[补充实验](mac-control/README.md)。

[comparison.csv](comparison.csv) 只覆盖 samples 和 limited。base、test 是各自的中位数。吞吐用墙钟时间除以操作数，单位 ns/op。latency、steady 用 p99.9 纳秒数。dense 用释放后停驻 200 ms 时的驻留量减去开始值，单位 MiB。pct、first、second 分别是全部轮次、前半、后半的同轮比值变化中位数，wins 仅统计候选严格更快或更小的轮次。low、high 是按二项分布选取的中位数双侧次序统计量边界，定义与[第一轮](../method.md)相同。独立同分布时名义覆盖率至少 95%，未做多重比较校正。顺序轮换、负载漂移和事后挑选复测项都会影响解释。单个区间不能证明所有场景均无回退。

## 复现

以仓库根目录作为 REPO。需要对应工具链、Git、锁文件中的离线 Cargo 依赖。使用新临时目录，所有探针都只改副本。对照基于 4dacc1e 的 crates、头文件和负载。若当前源码已改变，请从该提交导出输入，另从本报告取复核脚本。

```sh
REPO=$PWD
src=$REPO/benchmarks/experiments/tail-c/followup
tmp=$(mktemp -d)
cd "$tmp"
mkdir baseline
git -C "$REPO" archive 4dacc1e Cargo.toml Cargo.lock crates include benchmarks | tar -xf - -C baseline
python3 -B "$src/prepare.py" "$tmp/baseline" bundle
python3 -B "$src/debt.py" bundle
cp "$src"/{run,limited,repeat,guards,analyze}.py .
cp "$src/build.sh" .
sh build.sh mac
sh build.sh mac debt256
python3 -B run.py mac/bin smoke.csv smoke
python3 -B run.py mac/bin samples.csv full
python3 -B limited.py mac/bin limited.csv
python3 -B repeat.py macos mac/bin repeat.csv
```

[prepare.py](prepare.py) 仅保留 bomalloc 所需依赖，去掉其他分配器入口。原始工作区的完整 c-api 另测，防止把精简后的布局当成唯一结论。原生 Linux ARM64 用 linux 替换构建和 bin 路径里的 mac，复测参数用 linux-arm64。Windows 按[单独构建步骤](windows/README.md)。x86 裸机本次采用 [clang-linux](clang-linux) 和 pve 构建参数，使用临时根目录下的 xroot 系统根、ld/ld.lld 和 ld/llvm-ar。亦可在具备 Rust 的原生 Linux x64 上将脚本目标改为 x86_64-unknown-linux-gnu 并使用本机编译器，需将新构建当成独立试验。复制对应的 bin 和 Python 脚本到测试机，复测参数为 linux-x64。两台 x86 另执行 `python3 -B guards.py bin guards.csv`。

[build.sh](build.sh) 给直接 C 测试使用根 Cargo 默认发布配置，给基准工作区沿用 ThinLTO、单代码生成单元和 panic=abort。所有变体通过同一路径替换研究源文件或使用独立的构建目标目录来隔离。每次换库核对二进制，首测与限额复测各有同目录的 *.hashes.json 文件。Windows、Linux 和 macOS 使用各自的本地计时器，未将联网或编译计入分配耗时。
