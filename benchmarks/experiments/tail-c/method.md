# 数据索引和复核方法

[返回研究报告](README.md) · [基准定义](../../README.md) · [计时与校验代码](../../run.py)

同一台 Apple M6，先后使用 macOS ARM64（12 个逻辑 CPU，16 KiB 页）及同机 Lima Linux ARM64（6 vCPU，4 KiB 页）。rustc 1.101.0-nightly (4ebd25825)，Release，依赖锁定。没有固定 CPU 或频率。每个组合启动独立进程，计时组分时运行。各组先打乱顺序再轮换位置。宏观负载在后段变化明显，尤其 balance 和 verify，切勿把不同时段的绝对值相除。例子是 Linux 的直接 C 64 B 基线在 single 为 4.98 ns，在 verify 为 7.52 ns。这里保留全部轮次，未按成绩剔除。

| 平台 | 初筛与复测 | 预算追加实验 | 冷路径标记 | 环境和哈希 |
| --- | --- | --- | --- | --- |
| macOS | [raw.csv](macos/raw.csv) | [guard.csv](macos/guard.csv) | [events.csv](macos/events.csv) | [JSON](macos/environment.json) |
| Linux | [raw.csv](linux/raw.csv) | [guard.csv](linux/guard.csv) | [events.csv](linux/events.csv) | [JSON](linux/environment.json) |

每端 raw 4,500 行、guard 1,810 行，每行一个进程。events 为另外 192 个进程按位掩码分组的直方图，同进程多行。环境文件的 binaries 对应第一批，rust_controls 对应跨 crate 的 Rust 对照。samples_jsonl_sha256 是转换成 CSV 前第一批 2,076 行临时记录的摘要。归档核对使用三个 CSV 摘要。另有 macOS 的 [按大小计数](size.csv)、[升序首槽反例](late-ascending.csv) 和 [降序首槽反例](late.csv)。

在本目录执行以下命令复核，不运行分配器，也不写回数据。使用 Python 3.9+，请保留 assert。

```sh
python3 -B report.py
```

依次输出组别、场景、线程、变体、中位数、同轮变化中位数、严格更快轮数和中位数的次序统计量区间。吞吐取 elapsed_ns / operations，延迟取每进程合并线程后的 p999_ns，内存取 idle_rss 减 before_rss（转换为 MiB）。变化为 median(变体值 / 同轮基线值) − 1。列名 t250、t500 表示耗时至少达到对应纳秒数的样本数。脚本另列出每百万样本的频率、事件分布和非计时回放。胜次数不作为显著性检验。

区间按轮配对，以轮为观察单位。将 n 个百分比从小到大排列，取第 k 和第 n + 1 − k 个。k 取使二项分布 Bin(n, 0.5) 落在 0 到 k − 1 的概率不超过 0.025 的最大值。18、20、30 轮分别取第 5–14、6–15、10–21 位。不对同一进程内的样本做独立重采样。负载随时间变化可能破坏独立同分布假设，未做多重比较校正。band 行的四个上界为 512、2,048、4,608、65,536 B，后面三列依次为请求数、未命中与发生目录查找的请求数。

## 组别

| suite | 轮数 | 定义 |
| --- | ---: | --- |
| page | 12 | 36 个配置，基线、mid、reserve。沿用 scale 4，包括前 16,384 次 |
| callbacks | 16 | 原有四项 C 基准。[ordinary](probes/ordinary.diff) 分离默认 16 B 对齐释放，both 再加 reserve |
| dynamic | 16 | 独立 C 驱动。base / ordinary 各配默认构建和 ThinLTO + 单代码生成单元 |
| steady | 32 | 去掉每线程前 16,384 次，采样位置为 (轮号−1) × 13 mod 32 |
| trace | 1 | 原有 refill 独立回放 worker 0–3，含启动，按 worker 分进程 |
| resident | 6 | 16 线程首尾写 ends 或另每隔 4 KiB 写入 dense，空闲 200 ms 后协同回收 |
| confirm | 24 | 追加 8 个与 page 相同的配置，独立顺序 |
| split / burst | 16 | 使用原前缀，在完整路径前尝试缓存取出 [pop](probes/pop.diff)、放回 [push](probes/push.diff) 或两边都试 [split](probes/split.diff) |
| single | 18 | 动态库 base、once、只为 C 库构建设置 panic=abort 的原版 |
| callback / verify | 24 / 30 | once 对照。先测四种回调，再将独立动态库和部分回调交错 |
| share | 18 | 无标记，原负载。base、mid、share |
| balance | 12 或 6 | 无标记，六种预算分配，内存 6 轮，其余 12 轮 |
| loan | 20 或 6 | 无标记，base、lend，混合请求的 worker 编号加 4，独立内存实验不变 |

每组的实际进程位置见 position。顺序使用 run.schedule，种子依次为 241224（page 至 resident）、30177、30491、68593、37203、27182、14321、39871、511622（内存 413567）、412791。原有 Rust 比较工作区使用 ThinLTO、单代码生成单元、panic=abort。真实 C 调用使用根目录默认 release 配置构建的 cdylib，另有明确标出的构建参数对照。与历史前缀实验的同名变体实现有别，本次缓存探测传 Layout，不把裸 bin 编号交给调用者。

## 诊断窗口

[events 补丁](probes/events.diff) 仅用于 macOS/Linux 诊断副本，单独二进制，不在正式比较中启用。按 32 个采样相位跑四线程、scale 4，种子 9716。每进程抽取 65,536 次，低 6 位记录一次替换中经过的各分支，可同时命中多位。64 位值中的标志 64 表示每线程前 16,384 次。ge250、ge500、ge1000 是累计阈值，不能相加。

| 位值 | 观测点 |
| ---: | --- |
| 1 | 页申请进入 refill_buffered |
| 2 | 页归还绕过或溢出列表，走 return_pages |
| 4 | 小对象进入 refill_buffered，仍可直接从租约拿到对象 |
| 8 | 小对象入缓存受阻，进入 return_full，可能原地扩展成功 |
| 16 | 小对象执行 refill 寻找切片 |
| 32 | 页列表进入 return_full，可能只需扩展 |

设置 PHASE 为 0–31。full 不设置 SHORT，before_touch 设置 SHORT=1。两者均执行实际写入，后者提前读钟。stderr 按掩码输出命中次数和三档阈值。事件函数在相关分支内访问线程局部标记，会改变编译和耗时。因此只能用它分析构成，不能直接拿带标记数据给分配器排名。size.csv 则是单线程、无竞争的显式 Arena 独立计数。worker 每条 524,288 次，剔除启动段剩 507,904 次。按新申请的字节数统计 missed bin 和目录查找。页块用目录查找识别未命中。两种测法的切片选择不一定一致。

## 复现主要实验

探针均以 [c736b93](https://github.com/project-trames/bomalloc/tree/c736b93a34e957eff2090b6abd2e1d1917145aa7) 为基准。差异文件仅供隔离研究，既有缓存容量断言、接口约定与部分变体不相容。不要在开发分支直接应用。为每个变体创建新的空目录。举例在仓库根目录运行以下命令。

```sh
src=$PWD/benchmarks/experiments/tail-c/probes
tmp=$(mktemp -d)
git archive c736b93 | tar -xf - -C "$tmp"
cd "$tmp"
# 基线略去本行。其他变体按需替换文件名
git apply --unidiff-zero "$src/mid.diff"
cargo build --manifest-path benchmarks/Cargo.toml --locked --release --bin bomalloc-compare
benchmarks/target/release/bomalloc-compare bo latency 4 4
```

- [mid](probes/mid.diff)、[reserve](probes/reserve.diff)、[flex](probes/flex.diff)、[shift](probes/shift.diff)、[first](probes/first.diff)、[share](probes/share.diff) 是互斥策略。要测 [lend](probes/lend.diff)，基线也要使用文件里对 work.rs 的同一处序列调整。仅对混合负载计时使用它，按尺寸计数则保留原有 worker 编号。
- 测稳态单独叠加 [phase](probes/phase.diff)，测事件构成单独叠加 events。非计时回放使用 [sizes](probes/sizes.diff) 调整 refill，构建参数为 `--features counts --bin refill`，运行 `refill reserve 0 4`，worker 从 0 到 7。输出数组依次是请求、未命中、目录查找和同一轮的页归还。最后一项按新请求归组，不能作为旧块的尺寸，size.csv 已省略。
- 复制 [retention](probes/retention.rs.in) 或 [late](probes/late.rs.in) 到临时目录 benchmarks/src/bin 下，去掉 .in。前者运行 `retention ends` 或 `retention dense`，后者启用 counts 特性，去掉 .rev() 可得到升序对照。
- C 直接调用的 [once](probes/once.diff) 只在已验证长度后构建布局。基线不加补丁，abort 只给 cargo build 设置 CARGO_PROFILE_RELEASE_PANIC=abort。按下列命令在各自临时目录构建，运行时保持库在原路径，检查 otool -L 或 ldd 指向本次构建。

```sh
cargo build --release --locked -p bomalloc-ffi
for driver in client burst; do
    cc -O3 -std=c11 -Wall -Werror -pthread -Iinclude "$src/$driver.c" \
       -Ltarget/release -lbomalloc_ffi -Wl,-rpath,"$PWD/target/release" -o "$driver"
done
./client 64
./client 0
./burst 64
```

[client](probes/client.c) 使用 32、64、256、4096 参数各测 800 万次即时释放，0 表示 4,194,304 次混合替换。[burst](probes/burst.c) 的 64、8192、131072 分别同时保留 16,384、512、16 个对象。每批顺序释放。所有负载均检查数据，原有回调按 [c-api](../../src/bin/c-api.rs) 的规模系数 4 执行。本轮 macOS 驱动复制库后用 @loader_path 固定每个 C 程序的加载位置。
