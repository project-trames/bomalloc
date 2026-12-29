"""Reconstruct the balanced orders and compare each candidate to both controls."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

from matrix import NORMAL, PRESSURE, groups, schedule, sha

HOSTS = ["mac", "lima", "windows", "wsl", "pve"]
OPS = {
    "hot": 4194304,
    "batch": 1048576,
    "handoff": 131072,
    "resize": 131072,
    "chain": 131072,
    "climb": 131072,
    "saw": 32768,
    "large-saw": 8192,
    "run": 32768,
    "huge24": 32768,
    "edge16": 256,
    "edge64": 256,
    "over64": 256,
}


def read(h, follow=False):
    data = Path(h) / ("packed.jsonl" if follow else "samples.jsonl")
    meta = json.loads((Path(h) / ("packed.json" if follow else "meta.json")).read_text())
    assert sha(data) == meta["sha256"]
    rows = [json.loads(s) for s in data.read_text().splitlines()]
    assert [r["key"] for r in rows] == list(schedule(meta["suite"], follow))
    proofs = {}
    table = defaultdict(list)
    for r in rows:
        _, c, _, m = r["key"]
        n = r["operations"]
        proof = n, r.get("checksum")
        assert proofs.setdefault(c, proof) == proof and n > 0 and r["elapsed_ns"] > 0
        if c in NORMAL + PRESSURE:
            assert n == OPS.get(c, 2097152)
            assert r["checksum"] == (46 if c in PRESSURE else 17) * n
        if c == "latency4":
            assert 0 <= r["p50_ns"] <= r["p95_ns"] <= r["p99_ns"] <= r["p999_ns"]
        if c in ("saw", "large-saw"):
            assert r["capacity"] >= (32768 if c == "saw" else 131072)
            assert 0 <= r["same"] <= 2 * n
        table[c, m].append(r)
    print(h, len(rows), round(meta["end"] - meta["start"]), "s")
    return table, meta


def ns(rows, case):
    return [r["p999_ns"] if case == "latency4" else r["elapsed_ns"] / r["operations"] for r in rows]


def paired(v, ref):
    assert len(v) == len(ref) == 12 and min(ref) > 0
    d = [100 * (x / y - 1) for x, y in zip(v, ref)]
    shift = median(d)
    return [shift, sum(x < 0 for x in d), median(abs(x - shift) for x in d)]


def report(hosts, follow=False):
    inventories = {}
    refmode = "bound" if follow else "hint"
    with open("packed.csv" if follow else "results.csv", "w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "host",
                "case",
                "mode",
                "median_ns",
                "vs_base_pct",
                "wins_base",
                "mad_base_pp",
                f"vs_{refmode}_pct",
                f"wins_{refmode}",
                f"mad_{refmode}_pp",
                "same_addresses",
                "final_usable",
                "reserved",
            ]
        )
        for h in hosts:
            t, info = read(h, follow)
            if follow:
                assert (
                    json.loads((Path(h) / "meta.json").read_text())["binaries"].items()
                    <= info["binaries"].items()
                )
            inventories[h] = info["binaries"]
            for c, modes in groups(info["suite"], follow).items():
                b = ns(t[c, "base"], c)
                ref = ns(t[c, refmode], c)
                line = f"{c:13} {median(b):8.2f}"
                for m in modes:
                    rows = t[c, m]
                    v = ns(rows, c)
                    stats = paired(v, b)
                    extra = [
                        median(r[field] for r in rows) if field in rows[0] else ""
                        for field in ["same", "capacity", "reserved"]
                    ]
                    writer.writerow([h, c, m, median(v), *stats, *paired(v, ref), *extra])
                    if m != "base":
                        line += f" {m} {stats[0]:+.1f}({stats[1]})"
                print(line)
    if "wsl" in hosts and "pve" in hosts:
        assert inventories["wsl"] == inventories["pve"]


if __name__ == "__main__":
    report(sys.argv[1:] or HOSTS)
    report(sys.argv[1:] or HOSTS, True)
