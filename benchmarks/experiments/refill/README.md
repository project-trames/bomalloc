# 页缓存补充和尾延迟

同一台 Apple M6，分别运行 [macOS ARM64](darwin-arm64/raw.csv) 和 [Lima Linux ARM64](linux-arm64/raw.csv)。基线取自 `6876759` 的三个分配器 crate。新版在托管堆启用按复用情况扩展的页缓存，同时把线程缓存不可用时的分配和释放移到独立的冷路径。C 前缀和 ABI v2 均保持原样。计时反映两项改动的合计效果。

## 同机配对结果

每个平台 31 个配置，每个配置 12 对独立进程，规模系数为 4。每轮打乱配置顺序，每两轮交换同一配置的新旧执行顺序。下表列出各版本中位数和新版耗时更低的轮数。单位为 ns。吞吐场景用墙钟时间除以总操作数。尾延迟每 32 次抽样一次，计入释放旧对象、申请新对象和写首尾字节，四线程每轮共 65,536 个样本。计时器粒度约 42 ns，尤其会影响较短的分位数。

| 场景 | macOS 旧 → 新 | 更快轮数 | Linux 旧 → 新 | 更快轮数 |
| --- | ---: | ---: | ---: | ---: |
| 混合 1 线程 | 5.81 → 5.00 | 10 | 6.87 → 5.79 | 11 |
| 混合 4 线程 | 2.09 → 1.85 | 11 | 2.69 → 2.33 | 10 |
| 混合 8 线程 | 1.53 → 1.31 | 12 | 2.68 → 2.14 | 12 |
| p99.9 单线程 | 167 → 83 | 12 | 625 → 520.5 | 11 |
| p99.9 四线程 | 250 → 104.5 | 12 | 791 → 583 | 11 |
| C 固定大小 | 4.33 → 4.19 | 9 | 4.04 → 4.03 | 7 |
| C 混合大小 | 6.59 → 6.00 | 11 | 7.29 → 6.57 | 10 |
| C 调整大小 | 88.80 → 88.93 | 5 | 85.30 → 84.16 | 7 |
| SQLite | 785.24 → 790.22 | 5 | 805.51 → 807.94 | 4 |
| 一发四收 | 11.23 → 11.46 | 5 | 27.01 → 27.29 | 4 |
| JSON 单线程 | 305.53 → 308.47 | 5 | 314.42 → 332.42 | 2 |
| 树 4 线程 | 2.30 → 2.35 | 5 | 2.38 → 2.35 | 9 |

计算每对的 `新版 / 旧版 − 1` 再取中位数，四线程混合分配耗时分别下降 12.0% 和 15.9%，C 混合耗时下降 10.6% 和 10.7%。同轮比值的中位数与表中两列中位数的比值可以不同。SQLite 没有稳定改善。Linux 单线程 JSON 同轮增加 6.5%，四线程则下降 3.6%。这组测量不适合直接与此前[六方对照](../../results/six.md)的绝对值拼接排名。

## 目录查找和内存代价

单独的计数构建使用新版 `Arena<OsSource>`，只开关 `with_page_reserve()`。依次在独立进程中回放四个线程各自的 524,288 次请求，复用计时程序的随机数和尺寸生成逻辑。此处排除了线程间争用。每次分配只记录它有没有触发目录查找。计数区间截至最后一次替换槽位，不含最后清空存活对象的阶段。两平台计数相同，详见 [macOS 回放](darwin-arm64/traces.json) 和 [Linux 回放](linux-arm64/traces.json)。

| 页块 | 请求数 | 基础缓存需查目录 | 允许扩容后需查目录 |
| --- | ---: | ---: | ---: |
| 8 KiB | 65,465 | 1,166 | 335 |
| 16 KiB | 65,450 | 1,611 | 385 |
| 32 KiB | 65,403 | 4,501 | 297 |
| 64 KiB | 65,575 | 9,749 | 440 |

四种尺寸合计从 17,027 次降到 1,457 次。绕过或溢出缓存而直接归还的页块从 16,422 次降到 750 次。两种策略的自动回收计数均为零。由此可见，页块反复补充和归还是这组请求的主要可优化路径。回放没有对单个慢请求逐一归因。

页列表先存入至少两个块，随后被用空并再次发生未命中，才可在普通预算不足时继续扩容。每线程额外预算最多 2 MiB，每个页列表合计最多 1536 KiB、64 个块。基础缓存和扩容合计上限为 3648 KiB。显式 `local_buffered()` 默认仍是 1600 KiB。详见[所有权与上限](../../../docs/ownership.md)。

归还所有存活对象后，每条回放的缓存对象从 1.12 MiB 增至 3.12 MiB。Arena 保留的段由 8 MiB 增至 8–10 MiB。此时相对启动时的 RSS 增量中位数在 macOS 从 7.77 降至 6.36 MiB，Linux 从 5.98 降至 3.84 MiB。回放只写首尾，常驻页和段容量可以反向变化。密集写入、长期停驻和不同线程数下的 RSS 仍需单独评估。显式 flush 和 collect 后，每次的段保留量均为零。

## 复现

在本次实验对应的提交上，从仓库根目录运行。需要 Rust、Python 3.9 以上版本和项目原有的压测依赖。两边的驱动程序相同，旧版本只替换分配器代码。计时程序均使用默认 release 配置。最后单独构建启用计数器的回放程序。

```sh
set -eu
tmp=$(mktemp -d)
git archive 6876759 Cargo.toml Cargo.lock crates | tar -xf - -C "$tmp"
mkdir "$tmp/benchmarks"
cp -R benchmarks/Cargo.lock benchmarks/Cargo.toml benchmarks/build.rs benchmarks/src "$tmp/benchmarks/"
for root in "$tmp" .; do
    cargo build --locked --release --manifest-path "$root/benchmarks/Cargo.toml" \
        --target-dir "$root/benchmarks/target" --bin bomalloc-compare --bin app-bo --bin c-api
done
cargo build --locked --release --manifest-path benchmarks/Cargo.toml \
    --target-dir benchmarks/target --features counts --bin refill
python3 -B benchmarks/experiments/refill/trial.py "$tmp/result" --verify-source \
    --record "$tmp" "$tmp/benchmarks/target/release" benchmarks/target/release benchmarks/target/release/refill
```

仅读取归档时执行以下命令。加上 `--verify-source` 可以比对本地新版源码和运行脚本的哈希。归档还记录了旧版源码和各二进制文件的哈希。

```sh
for host in darwin-arm64 linux-arm64; do
    python3 -B benchmarks/experiments/refill/trial.py "benchmarks/experiments/refill/$host"
done
```

缓存容量检查和回放程序的静态检查可单独运行。

```sh
cargo test --locked -p bomalloc-core --features bench-internals --test buffer
cargo clippy --manifest-path benchmarks/Cargo.toml --release --locked --features counts --bin refill -- -D warnings
```
