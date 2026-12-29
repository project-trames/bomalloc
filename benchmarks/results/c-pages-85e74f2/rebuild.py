"""Verify the original measurements and render the five-platform report."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

import clients
import repeat

HERE = Path(__file__).resolve().parent
PREV = HERE.parent / "5434244"
sys.path.insert(0, str(PREV))
import audit


def supplemental(data, host, group):
    rows = defaultdict(list)
    paths = {"physical": "windows-p/repeat.jsonl", "rust_p": "windows-p/rust.jsonl"}
    path = HERE / paths.get(group, host + "/" + group + ".jsonl")
    for line in path.read_text().splitlines():
        r = json.loads(line)
        k = r["key"]
        if group == "clients":
            case, threads = str(k[1]), 1
        else:
            case, threads = k[1:3]
        label = "old" if k[-1] == "old" else "bo"
        if case == "latency":
            metric, x = "p999", r["p999_ns"]
        else:
            metric, x = "ns/op", r["elapsed_ns"] / r["operations"]
        rows[case, threads, metric, label].append(x)
    for key, values in rows.items():
        m = median(values)
        mad = median(abs(x - m) for x in values)
        n = len(values)
        assert n == (12 if group == "clients" else 32)
        data.append([host, group, *key, m, mad, n, n, values])


def rankings(data):
    lines = ["## 八家共同参加的 46 项吞吐", "按未舍入的中位数计算各家用时最低的项数，允许并列。", ""]
    lines.append("| 平台 | " + " | ".join(audit.labels.values()) + " | bo 距最快 ≤5% |")
    lines.append("| --- |" + " ---: |" * 9)
    for host in clients.HOSTS:
        rows = defaultdict(dict)
        for h, g, c, n, _, a, x, *_ in data:
            if h == host and g == "speed" and c not in audit.run.C_ABI:
                rows[c, n][a] = x
        assert len(rows) == 46 and all(r.keys() == audit.labels.keys() for r in rows.values())
        count, close = Counter(), 0
        for r in rows.values():
            best = min(r.values())
            count.update(k for k, v in r.items() if v == best)
            close += r["bo"] <= best * 1.05
        cells = [audit.names[host], *(str(count[k]) for k in audit.labels), str(close)]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def render(tmp):
    template = (PREV / "viewer.in").read_text()
    changes = [
        ("0.4.1 · 5434244", "C HEAP · 6855d41"),
        ("bomalloc 耗时最低的吞吐项", "八家共同参测的 46 项吞吐中 bomalloc 用时最低的项数"),
        ("46 项常规吞吐和 4 项额外扩缩容。C 与 SQLite 仅比较六家。",
         "八家共同参测，含 4 项扩缩容。"),
        ("tail:['尾延迟'", "capi:['C 与 SQLite','六家参测。ferroc 和 talc 没有同口径的回调适配。'],\ntail:['尾延迟'"),
        ("缓存对照", "改动前后"),
        ("新版本与 v0.4.0 分配逻辑对照", "独立 C 堆与原实现对照"),
        ("v0.4.0", "85e74f2"),
        ("ffi:['动态库'", "clients:['C 动态库','两版都用打包配置。0 为混合请求，其余为固定字节。'],\n"
                      "repeat:['加长复测','32 轮，规模 16。p999 为四线程延迟的 p99.9，单位 ns。'],\n"
                      "rust:['单独构建 Rust','关闭 FFI 的 Rust 工作区，32 轮加长复测。p999 的单位为 ns。'],\n"
                      "rust_p:['Rust 性能核','Windows 关闭 FFI，使用性能核，32 轮，规模 16。'],\n"
                      "physical:['仅性能核','仅 Windows。每个性能核取一个逻辑 CPU，32 轮，规模 16。'],\n"
                      "ffi:['打包策略'"),
        ("'policy','ffi']", "'policy','ffi','clients']"),
        ("ffi:'请求 B'", "clients:'请求 B',ffi:'请求 B'"),
    ]
    for old, new in changes:
        assert old in template, old
        template = template.replace(old, new)
    # publish.py uses the original speed group for its 50-row tables.
    # Split out the six-way rows only in the interactive view.
    cases = json.dumps(sorted(audit.run.C_ABI))
    split = "for (const row of data) if (row[1]==='speed' && " + cases + ".includes(row[2])) row[1]='capi'\n"
    template = template.replace("const groups={", split + "const groups={")
    (tmp / "viewer.in").write_text(template)
    data = json.loads((HERE / "data.json").read_text())
    assert {r[0] for r in data} == set(clients.HOSTS)
    for host in clients.HOSTS:
        supplemental(data, host, "clients")
        if host in repeat.HOSTS:
            supplemental(data, host, "repeat")
        if host == "windows":
            supplemental(data, host, "physical")
            supplemental(data, host, "rust_p")
        if host in ("mac", "windows"):
            supplemental(data, host, "rust")
    (tmp / "data.json").write_text(json.dumps(data, separators=(",", ":")))
    subprocess.run([sys.executable, "-B", PREV / "publish.py"], cwd=tmp, check=True)
    for name in ["index.html", "paired.csv", "tables.md"]:
        text = (tmp / name).read_text()
        if name == "tables.md":
            text = text.replace("256 KiB 借用上限", "C 独立堆与原实现").replace("v0.4.0", "85e74f2")
            text = rankings(data) + text.replace("## 吞吐排名", "## 加上六家参测的 C 与 SQLite 后的 50 项吞吐")
            text += "\n[同一打包策略下的动态库对照](clients.csv) · [32 轮加长复测](repeat.csv)\n"
        assert "v0.4.0" not in text
        (HERE / name).write_text(text)


if __name__ == "__main__":
    if not __debug__ or Path.cwd() != HERE:
        raise RuntimeError("Run from the report directory with assertions enabled")
    for script in [PREV / "audit.py", HERE / "clients.py", HERE / "repeat.py"]:
        subprocess.run([sys.executable, "-B", script], check=True)
    with tempfile.TemporaryDirectory() as folder:
        render(Path(folder))
