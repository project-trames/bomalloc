"""Long, order-balanced recheck of the most variable workloads."""
from pathlib import Path
import csv
import json
import os
import random
import subprocess
import sys
from statistics import median

from clients import digest

CASES = [
    ("mixed", 1), ("mixed", 2), ("mixed", 4), ("mixed", 8),
    ("hot", 4), ("bulk", 4), ("small-random", 4), ("striped", 4),
    ("remote", 4), ("latency", 4), ("c-mixed", 1), ("c-resize", 1),
]
EXT = ".exe" if os.name == "nt" else ""
HOSTS = ["mac", "lima", "windows", "wsl"]


def schedule():
    rng = random.Random(122904)
    for r in range(32):
        for c, n in rng.sample(CASES, len(CASES)):
            modes = ["old", "bo"]
            if r % 2:
                modes.reverse()
            for i, m in enumerate(modes):
                yield [r + 1, c, n, i + 1, m]


def collect(host):
    data = Path(host) / "repeat.jsonl"
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MALLOC_", "Malloc", "MIMALLOC_", "JEMALLOC_", "_RJEM_"))}
    inv = json.loads(data.with_name("environment.json").read_text())["hashes"]
    for root in [Path("bin"), Path("bin/old")]:
        for name in (("c-api" + EXT), ("bomalloc-compare" + EXT)):
            assert digest(root / name) == inv[str(root / name)]
    with data.open("x", newline="\n") as f:
        for k in schedule():
            _, c, n, _, mode = k
            d = Path("bin/old" if mode == "old" else "bin")
            if c.startswith("c-"):
                cmd = [d / ("c-api" + EXT), "bo", c, "16"]
            else:
                cmd = [d / ("bomalloc-compare" + EXT), "bo", c, str(n), "16"]
            row = json.loads(subprocess.check_output(cmd, env=env, timeout=90))
            print(json.dumps(dict(key=k, **row), separators=(",", ":")), file=f, flush=True)
    data.with_suffix(".sha256").write_bytes((digest(data) + "\n").encode())


def check(host, w, *, pure=False):
    path = Path(host.removesuffix("-rust"), "rust.jsonl") if pure else Path(host, "repeat.jsonl")
    cases = [k for k in CASES if not (pure and k[0].startswith("c-"))]
    assert digest(path) == path.with_suffix(".sha256").read_text().strip()
    data = list(map(json.loads, path.read_text().splitlines()))
    assert [r["key"] for r in data] == [k for k in schedule() if tuple(k[1:3]) in cases]
    per_thread = {
        "mixed": 131072, "hot": 2000000, "bulk": 524288,
        "small-random": 131072, "latency": 131072, "striped": 65536,
        "remote": 65536, "c-mixed": 262144, "c-resize": 65536,
    }
    for r in data:
        _, c, n, _, mode = r["key"]
        ops = r["operations"]
        assert r["elapsed_ns"] > 0 and ops > 0
        assert ops == 16 * n * per_thread[c]
        if c.startswith("c-"):
            assert r["checksum"] == 17 * ops + ops * (ops - 1) // 2
        if c == "latency":
            assert 0 <= r["p50_ns"] <= r["p95_ns"] <= r["p99_ns"] <= r["p999_ns"]
    for c, n in cases:
        old, new = (
            [r["p999_ns"] if c == "latency" else r["elapsed_ns"] / r["operations"]
             for r in data if r["key"][1:3] == [c, n] and r["key"][-1] == mode]
            for mode in ("old", "bo")
        )
        delta = [100 * (b / a - 1) for a, b in zip(old, new)]
        shift = median(delta)
        w.writerow([host, c, n, median(old), median(new), shift, sum(x < 0 for x in delta),
                    median(abs(x - shift) for x in delta)])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if "--run" in sys.argv:
        collect(sys.argv[2] if len(sys.argv) > 2 else "windows")
    else:
        with open("repeat.csv", "w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow("host case threads old_ns new_ns change_pct lower_rounds mad_pp".split())
            for h in HOSTS:
                check(h, writer)
            for h in ["mac", "windows", "windows-p"]:
                check(h + "-rust", writer, pure=True)
            topology = json.loads(Path("windows-p/mask.json").read_text())
            selected = topology["selected"]
            assert selected & topology["initial"] == selected
            cores = [(c, v) for i, c, v in topology["cpus"] if selected & (1 << i)]
            high = max(v for _, _, v in topology["cpus"])
            assert len(cores) == len({c for c, v in cores if v == high}) == 8
            check("windows-p", writer)
