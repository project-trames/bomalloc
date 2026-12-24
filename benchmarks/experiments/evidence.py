"""Validated address-space and page-policy measurements for the offline viewer."""
from pathlib import Path
from statistics import median, quantiles

from experiments import mapping, span
import lab
import run

HERE = Path(__file__).resolve().parent
PLATFORMS = {
    "darwin-arm64": ("Darwin", "arm64"),
    "linux-arm64": ("Linux", "aarch64"),
    "linux-x86_64": ("Linux", "x86_64"),
    "windows-x86_64": ("Windows", "AMD64"),
}
# Repeat the complete machine recording when an initial pass has large
# dispersion. Keep the first pass independently auditable and selectable.
FIRST = {"darwin-first-arm64": "darwin-arm64"}
LABELS = {"darwin-arm64": "macOS ARM64", "linux-arm64": "Linux ARM64",
          "linux-x86_64": "Linux x86-64", "windows-x86_64": "Windows x86-64"}
SUITES = {"span": span, "repeat": span, "mapping": mapping}


def address(rows):
    """A declined request has no elapsed-time or memory estimate."""
    good = [r for r in rows if r["status"] == "ok"]
    if not good:
        return {"ok": 0}
    spread = rows[0]["group"] == "spread"
    fields = ({"fill": "objects", "free": "objects", "refill": "objects",
               "alloc_only": "objects", "write_only": "objects", "read": "reads"}
              if spread else {"alloc": 1000, "touch": 1000, "free": 1000, "read": "reads"})
    cycle, mad = span.stats(good, scale="objects" if spread else 1000)
    result = dict(ok=len(good), cycle=cycle, mad=mad,
                  rss=span.delta(good, "prepared" if spread else "full"))
    for field, scale in fields.items():
        result[field] = span.stats(good, field + "_ns", scale)[0]
    if spread:
        result["alloc_mad"] = span.stats(good, "alloc_only_ns", "objects")[1]
        for field in ("map", "collect", "unmap"):
            result[field] = span.stats(good, field + "_ns", 1000)[0]
    return result


def endpoints(narrow, wide):
    """Pair equal work by round before computing the change in elapsed time."""
    first = {r["round"]: r for r in narrow}
    last = {r["round"]: r for r in wide}
    if first.keys() != last.keys() or len(first) != len(narrow) or len(last) != len(wide):
        raise ValueError("address endpoints have unmatched rounds")
    pairs = [(a, last[i]) for i, a in first.items()
             if a["status"] == last[i]["status"] == "ok"]
    if any(a[k] != b[k] for a, b in pairs for k in ("case", "objects", "reads")):
        raise ValueError("address endpoints have different work")
    result = {"ok": len(pairs)}
    if len(pairs) >= 2:
        for name in ("cycle", "alloc_only", "read", "map", "unmap"):
            field = name + "_ns"
            changes = [100 * (b[field] / a[field] - 1) for a, b in pairs]
            result[name] = quantiles(changes, n=4, method="inclusive")
    return result


def density(rows):
    group = rows[0]["group"]
    field = "elapsed_ns" if group == "control" else "combined_ns"
    ns, mad = lab.estimate(rows, field)
    result = dict(ns=ns, mad=mad, elapsed=lab.estimate(rows)[0])
    if group in ("mapping", "regions"):
        result.update(rss=mapping.delta(rows, "rss"), thp=mapping.delta(rows, "thp"),
                      held=median(r["points"]["freed"]["reserved"] / span.MIB for r in rows))
    if group == "remote":
        result["held"] = median(r["reserved_freed"] / span.MIB for r in rows)
    return result


def load(directory, reference, scripts, verify=False):
    machine = PLATFORMS[FIRST.get(directory, directory)]
    result = {"endpoints": {}}
    primary_binary = None
    for suite, module in SUITES.items():
        if suite == "mapping" and machine[0] != "Linux":
            continue
        if suite == "repeat" and not directory.endswith("-arm64"):
            continue
        meta, trials = module.read(HERE / suite / directory, verify)
        if ((meta["host"], meta["arch"]) != machine or meta["rounds"] != (24 if suite == "repeat" else 12)
                or meta["revision"] != reference["source_sha256"]
                or scripts.setdefault(module.__name__, meta["scripts"]) != meta["scripts"]
                or any(meta[k] != reference[k] for k in
                       ("os_release", "page_bytes", "cpus", "rustc", "rustflags"))):
            raise ValueError(f"mismatched {suite} measurements for {directory}")
        result[suite + "_rounds"] = meta["rounds"]
        if module is span:
            cells = {size: {distance: address(trials["spread", size, distance])
                            for distance in span.SPANS} for size in span.STRIDES}
            key = "repeat" if suite == "repeat" else "spread"
            result["endpoints"][key] = {
                size: endpoints(trials["spread", size, span.SPANS[0]],
                                trials["spread", size, span.SPANS[-1]])
                for size in span.STRIDES
            }
            if suite == "repeat":
                if meta["binary"] != primary_binary:
                    raise ValueError(f"binary changed between trials for {directory}")
                result["repeat"] = cells
                continue
            primary_binary = meta["binary"]
            result["spread"] = cells
            for group in ("wide", "policy"):
                if group not in span.plan(meta["host"]):
                    continue
                modes, sizes = span.plan(meta["host"])[group]
                result[group] = {size: {v: address(trials[group, size, v]) for v in modes}
                                 for size in sizes}
            if "overcommit_memory" in meta:
                result["overcommit"] = meta["overcommit_memory"]
        else:
            result["density"] = {group: {c: {v: density(trials[group, c, v]) for v in options}
                                        for c in cases}
                                 for group, (options, cases) in mapping.PLAN.items()}
    return result


def compare_recordings(initial, rerun):
    for k in ("source_sha256", "runner_sha256", "seed", "rounds", "scale", "sqlite",
              "work", "os", "arch", "cpu", "cpus", "os_release", "page_bytes",
              "rustc", "rustflags", "binary_sha256"):
        if initial[k] != rerun[k]:
            raise ValueError(f"replication differs in {k}")
    if (initial["raw_sha256"] == rerun["raw_sha256"]
            or initial["started_utc"] >= rerun["started_utc"]):
        raise ValueError("invalid recording order or reused samples")


def capacity(mib):
    return {"1048576": "1 TiB", "65536": "64 GiB", "16384": "16 GiB",
            "4096": "4 GiB", "1024": "1 GiB"}.get(mib, f"{int(mib):,} MiB")


def object_size(size):
    n = int(size)
    return f"{n >> 20} MiB" if n >= 1 << 20 else f"{n >> 10} KiB" if n >= 1024 else f"{n} B"


def samples(folder, directory):
    return (f"[原始样本]({folder}/{directory}/samples.jsonl) · "
            f"[环境和校验值]({folder}/{directory}/environment.json)")


def address_tables(data):
    lines = [
        "# 大地址范围实验", "",
        "[离线交互表](../results/index.html#spread) · [采集和复核方法](../lab.md#wide-allocations-and-sparse-address-spaces)", "",
        "## 固定 128 MiB 工作集，扩大地址跨度", "",
        "每轮把 64 个 2 MiB 段放进指定范围，预先触碰这些段，再用 bomalloc-core 做分配和跨线程归还。"
        "1 TiB 是首尾地址范围。RSS 增量取预触碰后的进程读数，包含段头。"
        "每种大小和跨度各跑 12 个进程，校验三次分配得到的地址集合相同。", "",
        "表内时间单位为 ns/对象。周期包含四线程归还、原线程重新分配和每个对象的一次写入。"
        "纯分配和单独写入来自另一次拆分测量，纯分配包含记录返回指针。读列按跨段轮换的每次读取消耗计。"
        "各列单独取中位数，不能直接相加。相对 MAD 为周期的中位数绝对偏差除以中位数。", "",
        "1 MiB 对象每段只能放一个，每轮仅 64 个对象，归还计时中的线程同步开销占比较大。"
        "判断地址跨度对分配器的影响时优先查看纯分配列。", "",
        "### 从 128 MiB 到 1 TiB 的同轮耗时变化", "",
        "每轮将 1 TiB 耗时除以 128 MiB 耗时，减 1 后换算为百分数。正值表示耗时增加。"
        "先配对再汇总，和两列中位数相除的结果会有差异。每格为中位数和括号内的第 25、75 百分位，"
        "表示轮间波动。准备阶段包括地址预留、启用 64 段和预触碰。单独计时的准备和解除映射均不计入周期。"
        "Windows 内存列使用进程工作集。", "",
        "| 环境 | 对象 | 配对 | 周期 % | 纯分配 % | 跨段读 % | 准备 % | 解除映射 % |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    def change(sample, key):
        if key not in sample:
            return "—"
        q1, mid, q3 = ("0.0" if abs(x) < .05 else f"{x:+.1f}" for x in sample[key])
        return f"{mid} ({q1}, {q3})"

    for d in data:
        for size, t in d["endpoints"]["spread"].items():
            changes = " | ".join(change(t, k) for k in ("cycle", "alloc_only", "read", "map", "unmap"))
            lines.append(f"| {LABELS[d['directory']]} | {object_size(size)} | {t['ok']} | {changes} |")
    lines.append("")
    for d in data:
        directory = d["directory"]
        lines.extend([f"### {LABELS[directory]}", "", samples("span", directory), "",
                      "| 对象 | 跨度 | 成功 | 周期 | 相对 MAD | 归还 | 纯分配 | 单独写入 | 读 | RSS 增量 MiB |",
                      "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for size, cells in d["spread"].items():
            for distance, t in cells.items():
                label = f"| {object_size(size)} | {capacity(distance)} | {t['ok']}/12 |"
                if not t["ok"]:
                    lines.append(label + " 未能预留 | — | — | — | — | — | — |")
                    continue
                lines.append(label + f" {t['cycle']:.2f} | {t['mad']:.1f}% | {t['free']:.2f} |"
                             f" {t['alloc_only']:.2f} | {t['write_only']:.2f} | {t['read']:.2f} |"
                             f" {t['rss']:.2f} |")
        lines.append("")
    lines.extend(["## ARM64 独立复测", "",
                  "第一批 12 轮，第二批用同一个二进制重新运行 24 轮。两批分别报告，不合并。"
                  "端点的时间均为 ns/对象，相对 MAD 只对应纯分配。其余跨度在交互表中可查。", "",
                  "| 环境 | 对象 | 跨度 | 第一批周期 | 复测周期 | 第一批纯分配 | 复测纯分配 | 两批相对 MAD % |",
                  "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"])
    for d in data:
        if "repeat" not in d:
            continue
        for size, cells in d["repeat"].items():
            for distance in (span.SPANS[0], span.SPANS[-1]):
                a, b = d["spread"][size][distance], cells[distance]
                label = f"| {LABELS[d['directory']]} | {object_size(size)} | {capacity(distance)} |"
                if a["ok"] != d["span_rounds"] or b["ok"] != d["repeat_rounds"]:
                    raise ValueError(f"incomplete ARM64 replicate {label}")
                lines.append(label + f" {a['cycle']:.2f} | {b['cycle']:.2f} | {a['alloc_only']:.2f} |"
                             f" {b['alloc_only']:.2f} | {a['alloc_mad']:.1f} / {b['alloc_mad']:.1f} |")
    lines.append("")
    for d in data:
        if "repeat" in d:
            lines.append(f"- {LABELS[d['directory']]} 复测 · {samples('repeat', d['directory'])}")
    for first, host in FIRST.items():
        lines.extend(["", f"{LABELS[host]} 首批数据波动较大，整套实验另行重跑。"
                      "上表统一采用重跑的 12 轮及独立 24 轮，首批可在交互表中另选。"
                      f"首批 12 轮 · {samples('span', first)}。首批 24 轮 · {samples('repeat', first)}。"])
    lines.extend(["", "## 单次大块申请", "",
                  "按请求大小分别向四个分配器申请一块连续内存。每次只写分散的 128 个字节，包含首尾。"
                  "每格依次给出成功次数、申请加首次写入加释放的中位耗时（µs），以及写入后的 RSS 增量（MiB）。"
                  "不计入中间用于验证和测量的读操作。未成功的请求不参与耗时统计。"
                  "Windows 将单次申请限制在 64 和 256 MiB，跨段实验仍覆盖 1 TiB。", "",
                  "| 环境 | 申请 | bomalloc | mimalloc | jemalloc | 系统 |",
                  "| --- | ---: | ---: | ---: | ---: | ---: |"])

    def cell(t):
        if not t["ok"]:
            return "0/12 拒绝"
        return f"{t['ok']}/12 · {t['cycle']:.2f} · {t['rss']:.2f}"

    for d in data:
        for size, cells in d["wide"].items():
            values = " | ".join(cell(cells[name]) for name in run.NAMES)
            lines.append(f"| {LABELS[d['directory']]} | {capacity(size)} | {values} |")
    lines.extend(["", "## Linux 映射策略对照", "",
                  "只替换显式 Arena 的底层映射方式，保留同一组请求、写入和验证。表格单位和上节一致。"
                  "实验的 MAP_NORESERVE 可能让先前拒绝的申请成功，后续写入仍可能失败。"
                  "默认堆保留普通映射。参见 [mmap(2)](https://man7.org/linux/man-pages/man2/mmap.2.html)"
                  " 和 [Linux 提交策略](https://docs.kernel.org/mm/overcommit-accounting.html)。", "",
                  "| 环境 | overcommit_memory | 申请 | 普通映射 | MAP_NORESERVE |",
                  "| --- | ---: | ---: | ---: | ---: |"])
    for d in data:
        for size, cells in d.get("policy", {}).items():
            lines.append(f"| {LABELS[d['directory']]} | {d['overcommit']} | {capacity(size)} | "
                         f"{cell(cells['ordinary'])} | {cell(cells['noreserve'])} |")
    return "\n".join(lines) + "\n"


def mapping_tables(data):
    labels = {"none": "不写载荷", "sparse": "稀疏", "dense": "密集",
              "fade": "密集转稀疏", "late": "稀疏转密集"}
    lines = [
        "# Linux 大页与稀疏写入", "",
        "[离线交互表](../results/index.html#density) · [实验方法](../lab.md#linux-mapping-density)", "",
        "每组 12 轮，每轮轮换构建版本。普通版关闭分配器的大页提示，内核仍可以自行选择页大小。"
        "默认版对连续小对象增长最多建议 7 个段，再用普通段重新采样。"
        "每个 31.5 MiB 大块缓存区单独判断密度。写入阶段的驻留内存与匿名大页均为扣除基线后的 MiB。", "",
    ]
    for d in data:
        if "density" not in d:
            continue
        t = d["density"]
        lines.extend([f"## {LABELS[d['directory']]}", "", samples("mapping", d["directory"]), "",
                      "### 连续分配与映射", "",
                      "每格时间为分配、指定写入和释放的中位数，单位 ns/对象。"
                      "后两列按普通版、3 次、7 次、15 次的顺序列出占用。", "",
                      "| 对象 | 写入 | 普通 | 3 次 | 默认 7 次 | 15 次 | RSS 增量 | 匿名大页 |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for case, cells in t["mapping"].items():
            size, pattern = case.split("/")
            row = " | ".join(f"{cells[v]['ns']:.2f}" for v in mapping.DEPTHS)
            memory = [" / ".join(f"{cells[v][k]:.1f}" for v in mapping.DEPTHS)
                      for k in ("rss", "thp")]
            lines.append(f"| {object_size(size)} | {labels[pattern]} | {row} | {' | '.join(memory)} |")
        lines.extend(["", "### 大块缓存", "",
                      "分配、写入和释放时间按每块 µs 计。比值为普通版时间除以默认版时间。"
                      "相对 MAD 和内存数字按普通版、默认版排列。每个进程使用 4 个缓存区，"
                      "释放后最多保留一个 31.5 MiB 空区，显式回收后预留为零。", "",
                      "| 块 | 写入 | 普通 µs | 默认 µs | 比值 | 相对 MAD % | RSS 增量 | 匿名大页 |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for case, cells in t["regions"].items():
            size, pattern = case.split("/")
            a, b = cells["ordinary"], cells["default"]
            lines.append(f"| {object_size(size)} | {labels[pattern]} | {a['ns']/1000:.2f} | "
                         f"{b['ns']/1000:.2f} | {a['ns']/b['ns']:.2f}× | {a['mad']:.1f} / {b['mad']:.1f} | "
                         f"{a['rss']:.2f} / {b['rss']:.2f} | {a['thp']:.1f} / {b['thp']:.1f} |")
        lines.extend(["", "### 跨线程释放和重新分配", "",
                      "每个对象 64 B。合计时间包含原线程重新分配和写入，单位 ns/对象。"
                      "保留量是在归还线程退出前记录的分配器预留量。", "",
                      "| 归还线程 | 载荷 | 普通合计 | 3 次 | 默认 7 次 | 15 次 | 普通 / 默认仅释放 | 普通 / 默认保留 MiB |",
                      "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"])
        for case, cells in t["remote"].items():
            workers, factor = case.split("/")
            a, b = cells["ordinary"], cells["default"]
            times = " | ".join(f"{cells[v]['ns']:.2f}" for v in mapping.DEPTHS)
            lines.append(f"| {workers} | {int(factor) * 16} MiB | {times} | "
                         f"{a['elapsed']:.2f} / {b['elapsed']:.2f} | {a['held']:.1f} / {b['held']:.1f} |")
        lines.extend(["", "### 通用负载", "",
                      "| 场景 | 线程 | 普通 ns | 默认 ns | 比值 | 普通 / 默认相对 MAD % |",
                      "| --- | ---: | ---: | ---: | ---: | ---: |"])
        for case, cells in t["control"].items():
            name, workers = case.split("/")
            a, b = cells["ordinary"], cells["default"]
            lines.append(f"| {name} | {workers} | {a['ns']:.2f} | {b['ns']:.2f} | "
                         f"{a['ns']/b['ns']:.2f}× | {a['mad']:.1f} / {b['mad']:.1f} |")
        lines.append("")
    return "\n".join(lines)
