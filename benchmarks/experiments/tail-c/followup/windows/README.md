# Windows x86-64 复核

原生 Windows 11，内部版本 26300.10251，i7-12700K，20 个逻辑处理器。使用 Rust nightly-2026-10-16 x86_64-pc-windows-msvc、VS 2022 的 cl 19.37.32822 x64，以及 Python 3.11.3。未固定线程到 P 核或 E 核。内存列为进程工作集的增量。分位数的可见步长为 100 ns，同时比较 ≥500 ns 和 ≥1 µs 的频率。

## 数据与构建

- [样本](samples.csv) 聚合 1,632 次正式进程，另用 70 个进程执行冒烟检查。两轮独立批次采用统一的 run.py 顺序。校验了样本数、命令位置、操作数和可用的校验和。
- [文件哈希](samples.hashes.json) 与[环境及 PE 代码段哈希](winmeta.json) 对应本轮实测产物。驱动采用 `cl /O2 /std:c11`，通过 `bomalloc_ffi.dll.lib` 直接导入同一目录中的 DLL。两种驱动均只在计时区间两端读取 QueryPerformanceCounter 和频率。检查导入表，并分别对两个 DLL 执行带 Windows 线程适配的原有 ABI 用例和动态加载用例。
- 预备构建中，多个工作树共用 target 目录时曾出现两个 DLL 哈希相同。正式测量前，所有变体改用独立的空 target 目录。另以空目录各自重建两个 DLL，分别验证其 PE 的 `.text` 哈希与对应实测文件相同。base 和 once 两个 DLL 的代码段不同，client.exe 和 burst.exe 的代码段各自跨组相同。未将预备构建计入结果。

## 复现

在 x64 Native Tools 命令行的独立临时目录下，按上层方法准备 bundle、run.py 和离线 Cargo 依赖。复制本目录内的 [adapt.py](adapt.py)、[bo_threads.h](bo_threads.h)、[buildwin.py](buildwin.py) 和 [inspect_pe.py](inspect_pe.py)。将 REPO 环境变量设为 bomalloc 源码根目录。复核脚本按实测步骤整理，bo_threads.h 仅用于非计时 ABI 测试。

```bat
python adapt.py bundle\base "%REPO%\checks"
python buildwin.py
for %v in (base once) do cargo +nightly-2026-10-16 build --locked --offline --release --manifest-path bundle\%v\Cargo.toml --target-dir proof-%v -p bomalloc-ffi
python inspect_pe.py
python run.py bin smoke.csv smoke
python run.py bin samples.csv full
```

使用 `dumpbin /exports` 和 `dumpbin /disasm` 查看实测 DLL。基线在 bo_malloc 中把对齐 16 和总长传入独立调用。once 在该入口内已经可以看到尺寸类索引、取出链表首块和更新列表余量的操作。bo_malloc 与下一导出符号 bo_malloc_usable_size 的起始地址相距 176 B 和 496 B，其中含有异常处理和填充，不能直接用来比较热路径执行指令数。仅凭这些形态差异无法把耗时变化归因于某一条指令。

## A/A/B 对照

另建测试目录，复制首轮的 base、once 子目录和 lend/bomalloc-compare.exe。用 base 的 client.exe 和 burst.exe 分别替换复测目录中 once 的同名程序，做到调用方文件逐字节相同。两组 DLL 保持原样。复测前后逐个核对文件 SHA-256，两个 DLL 和其他基准均与首轮哈希一致。

将上层的 repeat.py、run.py、limited.py 和 analyze.py 放入该目录，执行 `python repeat.py windows bin repeat.csv`。额外 [936 个进程](repeat.csv) 中，C 相关 11 项各 24 轮，remote 48 轮。每轮有两个使用相同基线文件的进程，再加一个候选，三种标签每 6 轮轮换全部顺序。C 的候选为 once，remote 为 lend。复测将 c-resize、SQLite 和 remote 的规模系数从 2 提到 4，比较同轮耗时比。

## 固定 alloc16 调用边界

[noinline.py](noinline.py) 将 once 复制到 hold，只把新增的 alloc16 从 `#[inline(always)]` 改成 `#[inline(never)]`。与上面同样的驱动在两组中逐字节相同，基线沿用原产物。另建目标目录构建 hold，执行原 ABI 与动态加载校验。仍用 24 轮 A/A/B 的相同 C 场景顺序，略去 remote。为复用测量和校验逻辑，[noinline.csv](noinline.csv) 及[对应的哈希](noinline.hashes.json) 中的 once 标签专指 hold。两个实验各自只和同轮基线比较。

改动后，bo_malloc 内可见独立调用，入口与下一个导出符号相距 144 B。固定 64 B 立即释放配对慢 4.89%，区间 [+3.45%, +5.93%]，两次基线相差 +0.10%。4 KiB 和 8 KiB 各慢 7.95% 和 7.69%，混合和 64 B 批量均快 7.59%。仅增加这一调用边界仍有固定大小回退，无法从本对照区分常量传播、寄存器使用与代码布局各自的影响。

将 noinline.py 放到与构建脚本及上层 run.py、repeat.py、analyze.py 相同的临时目录。沿用第一次的 bin、bundle，切勿用已替换客户端的复测目录覆盖原 bin。

```bat
python noinline.py prepare
python buildwin.py hold
python noinline.py run
python noinline.py check noinline.csv
```

## 小对象借用单独计账

按上层方法生成 bundle/debt256 后，执行 `python buildwin.py debt256` 与 `python limited.py bin limited.csv`。共 [594 个进程](limited.csv)。[哈希](limited.hashes.json) 中的原基线及 lend 三个基准均与首批完全一致。

最后用相同的两个 bomalloc-compare.exe 执行 `python guards.py bin guards.csv`，每项 36 轮，每轮两次基线和一次 debt256。[324 条记录](guards.csv) 的可执行文件哈希均与 limited 阶段一致。medium-random 和 shuffled 的规模系数从 1 提至 2，remote 仍为 2。
