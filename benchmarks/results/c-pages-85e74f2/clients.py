"""Paired external clients, both using the packaging panic strategy."""
import csv
import hashlib
import json
import os
from pathlib import Path
import random
from statistics import median
import subprocess
import sys

SIZES = [0, 16, 64, 256]
HOSTS = ["mac", "lima", "windows", "wsl", "pve"]


def schedule():
    rng = random.Random(122903)
    for r in range(12):
        for size in rng.sample(SIZES, 4):
            order = ["old", "abort"]
            if (r + SIZES.index(size)) % 2:
                order.reverse()
            for i, version in enumerate(order):
                yield [r + 1, size, i + 1, version]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def collect(h):
    d = Path(h)
    inv = json.loads((d / "environment.json").read_text())["hashes"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "DYLD_", "MALLOC_", "Malloc"))}
    for v in ["old", "abort"]:
        for p in (Path("bin") / v).iterdir():
            assert digest(p) == inv[str(p)]
    path = d / "clients.jsonl"
    with path.open("x", newline="\n") as f:
        for key in schedule():
            binary = Path("bin") / key[-1] / ("client.exe" if os.name == "nt" else "client")
            row = json.loads(subprocess.check_output([binary, str(key[1])], env=env, timeout=90))
            print(json.dumps(dict(key=key, **row),separators=(",", ":")), file=f, flush=True)
    (d / "clients.sha256").write_bytes((digest(path) + "\n").encode())


def verify(h):
    path = Path(h) / "clients.jsonl"
    assert digest(path) == path.with_suffix(".sha256").read_text().strip()
    rows = list(map(json.loads, path.read_text().splitlines()))
    assert [r["key"] for r in rows] == list(schedule())
    for row in rows:
        n = 8000000 if row["key"][1] else 4194304
        assert row["operations"] == n and row["elapsed_ns"] > 0 and row["checksum"] == 17 * n
    for size in SIZES:
        old, new = (
            [r["elapsed_ns"] / r["operations"] for r in rows if r["key"][1::2] == [size, v]]
            for v in ["old", "abort"]
        )
        diffs = [100 * (b / a - 1) for a, b in zip(old, new)]
        yield h, size, median(old), median(new), median(diffs), sum(d < 0 for d in diffs)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    if len(sys.argv) > 1:
        collect(sys.argv[1])
    else:
        with open("clients.csv", "w", newline="") as f:
            out = csv.writer(f, lineterminator="\n")
            out.writerow(["host", "size", "old_ns", "new_ns", "change_pct", "faster_rounds"])
            for h in HOSTS:
                out.writerows(verify(h))
