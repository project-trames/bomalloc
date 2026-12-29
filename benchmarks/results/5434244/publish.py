"""Render the self-contained viewer and comparison tables from audit.py output."""

import csv, json
from pathlib import Path
from audit import names, hosts, labels, run, span, med
from stats import data, group, changes, wins

platforms = list(dict.fromkeys(r[0] for r in data))
html = (
    Path("viewer.in")
    .read_text()
    .replace("DATASET", json.dumps(data, separators=(",", ":")))
    .replace("HOSTS", json.dumps({k: names[k] for k in platforms}))
    .replace("LABELS", json.dumps(labels))
)
Path("index.html").write_text(html)
lines = []


def p(s=""):
    lines.append(s + "\n")


def row(*xs):
    lines.append("| " + " | ".join(map(str, xs)) + " |")


def header(*xs):
    row(*xs)
    row(*(["---"] + ["---:"] * (len(xs) - 1)))


def section(title, explain):
    p("\n## " + title)
    p(explain)


def fmt(v):
    return "—" if v is None else f"{round(v,2) or 0:.2f}"


def get(h, g, c, n, m, a="bo"):
    return group(h, g).get((c, n, m), {}).get(a, (None,))[0]


def change(h, g, c, n, m):
    for case, count, key, x, y, d, b in changes(h, g):
        if (case, count, key) == (c, n, m):
            return f"{d:+.1f}% ({b})"
    return "—"


def table(title, desc, rows, func):
    section(title, desc)
    header("负载", *(names[h] for h in platforms))
    for key, c, n, u in rows:
        row(key, *(func(h, c, n, u) for h in platforms))


section(
    "吞吐排名",
    "每项按进程耗时除以操作总数，取未舍入中位数，越低越好。46 项常规吞吐加 4 项扩缩容。最后一列计入最快项。计数允许并列。",
)
header("平台", *labels.values(), "bo 距最快 ≤5%")
for h in platforms:
    count, w, near, pairs = wins(h)
    assert count == 50
    row(names[h], *(w[a] for a in labels), near)
section(
    "与每家逐项比较",
    "每格依次为 bomalloc 耗时低于对方 95%、在 95%–105% 内、高于对方 105% 的项数。ferroc 和 talc 各有 46 项，其余各有 50 项。",
)
header("平台", *list(labels.values())[1:])
for h in platforms:
    pairs = wins(h)[3]
    row(
        names[h],
        *[" / ".join(str(pairs[a][k]) for k in "WTL") for a in list(labels)[1:]],
    )


def fast(h, c, n, k):
    r = group(h, "speed" if k == "ns/op" else "tail")[c, n, k]
    a = min((a for a in r if a != "bo"), key=lambda a: r[a][0])
    return fmt(r["bo"][0]) + " / " + a + " " + fmt(r[a][0])


speed = sorted(group(platforms[0], "speed"))
table(
    "场景明细",
    "每格为 bomalloc 与最快对手的 ns/op。mi 为 mimalloc，je 为 jemalloc，sn 为 snmalloc，rp 为 rpmalloc，sys 为系统分配器。线程数按测试驱动定义。",
    [(f"{c} × {n}", c, n, k) for c, n, k in speed],
    fast,
)
table(
    "混合负载尾延迟",
    "单位为 ns。每格为 bomalloc 和该行最低的对手，均为进程分位数的中位数。",
    [
        (f"{pctl} × {n}", "latency", n, k)
        for n in (1, 4)
        for k, pctl in [
            ("p50", "p50"),
            ("p95", "p95"),
            ("p99", "p99"),
            ("p999", "p99.9"),
        ]
    ],
    fast,
)
table(
    "内存占用",
    "bomalloc 满载、空闲、主动回收后相对基线的 RSS 增量，单位 MiB。Windows 使用工作集。",
    [(f"{c} × {n}", c, n, "") for c, ns in run.MEMORY.items() for n in ns],
    lambda h, c, n, k: " / ".join(
        fmt(get(h, "memory", c, n, t)) for t in ("full", "idle", "trimmed")
    ),
)
table(
    "256 KiB 借用上限",
    "每轮用新版耗时除以 v0.4.0 对照耗时再减一，取八轮中位数。括号为新版耗时较低的轮数，负值更快。延迟行用 p99.9。",
    [
        (f"{c} × {n}", c, n, k)
        for c, n, k, *_ in changes(platforms[0], "cache")
        if k in ("ns/op", "p999")
    ],
    lambda h, c, n, k: change(h, "cache", c, n, k),
)
table(
    "FFI 打包策略",
    "独立动态库客户端。每格为 abort 相对 unwind 的耗时变化，括号为 abort 较快的轮数。",
    [
        (c + " B" if c != "0" else "混合", c, 1, "ns/op")
        for c in ["0", "16", "64", "256"]
    ],
    lambda h, c, n, k: change(h, "ffi", c, n, k),
)
table(
    "大地址范围",
    "固定 128 MiB 有效区域，每个对象释放和补充分配合计耗时，单位 ns。每格从 128 MiB 跨度到 1 TiB 跨度。",
    [(c + " B", c, 1, "cycle ns") for c in span.STRIDES],
    lambda h, c, n, k: " → ".join(
        fmt(get(h, "spread", c, n, k, a)) for a in ["128", "1048576"]
    ),
)
table(
    "连续申请与触页",
    "bomalloc 单次申请、128 点写入和释放合计耗时，单位 µs。Windows 仅测 64、256 MiB。",
    [(c + " MiB", c, 1, "cycle µs") for c in span.WIDE],
    lambda h, c, n, k: fmt(get(h, "wide", c, n, k)),
)
section(
    "Linux 映射策略",
    "直接映射的普通模式与 MAP_NORESERVE 模式，单位 µs。只代表稀疏触页实验。",
)
header("请求", *(names[h] for h in platforms if hosts[h] == "Linux"))
for c in span.WIDE:
    row(
        c + " MiB",
        *(
            " / ".join(
                fmt(get(h, "policy", c, 1, "cycle µs", a))
                for a in ("ordinary", "noreserve")
            )
            for h in platforms
            if hosts[h] == "Linux"
        ),
    )
section(
    "大地址请求成功次数",
    "各列为该规模下完成申请、触页和校验的次数。分母为每个实现的总尝试次数。",
)
header("平台与请求量", "bo", "mi", "je", "sys", "普通映射", "MAP_NORESERVE")
for h in platforms:
    for size in span.WIDE:
        observed = {
            a: f"{l}/{t}"
            for host, g, c, n, k, a, m, d, l, t, v in data
            if host == h
            and c == size
            and g in ("wide", "policy")
            and k in ("cycle µs", "unavailable")
        }
        if observed:
            row(
                names[h] + " · " + size + " MiB",
                *(
                    observed.get(a, "—")
                    for a in ("bo", "mi", "je", "sys", "ordinary", "noreserve")
                ),
            )
Path("tables.md").write_text(
    "# 逐项对照\n\n[报告](README.md) · [交互表](index.html) · [全部中位数和 MAD](summary.csv)\n"
    + "\n".join(lines)
    + "\n"
)
with open("paired.csv", "w", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(
        "host group case threads metric current baseline current_median baseline_median change_unit paired_median lower_rounds rounds".split()
    )
    for h in platforms:
        for g in ["cache", "ffi"]:
            for (c, n, k), series in sorted(group(h, g).items()):
                a, b = ("bo", "old") if g == "cache" else ("abort", "unwind")
                x, X = series[a]
                y, Y = series[b]
                memory = c in run.MEMORY
                delta = (
                    [i - j if memory else 100 * (i / j - 1) for i, j in zip(X, Y)]
                    if memory or min(Y) > 0
                    else []
                )
                writer.writerow(
                    [
                        h,
                        g,
                        c,
                        n,
                        k,
                        a,
                        b,
                        x,
                        y,
                        "MiB" if memory else "%",
                        med(delta) if delta else None,
                        sum(i < j for i, j in zip(X, Y)),
                        len(X),
                    ]
                )
