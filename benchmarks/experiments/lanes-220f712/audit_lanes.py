"""Rebuild the paired comparisons from the two independent process matrices."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

from bench import DENSE, MODES, NORMAL, PRESSURE, SECOND, cases, order, sha

# bench adds the previous study to sys.path for standalone analysis.
from audit import HOSTS, OPS, ns, paired


def check_row(row):
    _, c, _, m = row["key"]
    n = row["operations"]
    assert n > 0 and row["elapsed_ns"] > 0
    if c in NORMAL + PRESSURE:
        assert n == OPS.get(c, 2097152)
        assert row["checksum"] == (46 if c in PRESSURE else 17) * n
    if c in DENSE:
        assert n == 8 * 65536 and row["checksum"] == 17 * n
        assert row["requested"] == dict(tiny16=1048576, odd=6309536, uniform=8416015)[c]
        assert row["requested"] <= row["first"] <= row["reserved"]
        assert row["requested"] <= row["last"] <= row["reserved"]
        assert 8 * row["requested"] <= row["capacity_sum"] <= 8 * row["reserved"]
        if m == "base":
            assert row["capacity_sum"] == row["requested"] * 8
    if c == "latency4":
        assert 0 <= row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["p999_ns"]
    if c in ("saw", "large-saw"):
        assert row["capacity"] >= (32768 if c == "saw" else 131072)
        assert 0 <= row["same"] <= 2 * n


def read(path, modes):
    data = path / "samples.jsonl"
    info = json.loads((path / "meta.json").read_text())
    assert sha(data) == info["sha256"]
    rows = [json.loads(s) for s in data.read_text().splitlines()]
    assert [row["key"] for row in rows] == list(order(info["suite"], modes))
    proofs = {}
    table = defaultdict(list)
    for row in rows:
        _, c, _, m = row["key"]
        check_row(row)
        proof = row["operations"], row.get("checksum")
        assert proofs.setdefault(c, proof) == proof
        table[c, m].append(row)
    print(path, len(rows))
    return info, table


def report(hosts):
    inventories = {}
    output = []
    fields = ["same", "capacity", "reserved", "requested", "first", "last", "capacity_sum"]
    for stage, modes in [("first", MODES), ("repeat", SECOND)]:
        for h in hosts:
            path = Path(h) if stage == "first" else Path("repeat") / h
            info, table = read(path, modes)
            inventories[stage, h] = info["binaries"]
            if stage == "repeat":
                assert inventories["first", h].items() <= inventories[stage, h].items()
            for c in cases(info["suite"]):
                controls = [ns(table[c, k], c) for k in modes[:3]]
                for m in modes:
                    rows = table[c, m]
                    v = ns(rows, c)
                    stats = [x for control in controls for x in paired(v, control)]
                    extra = [median(r[f] for r in rows) if f in rows[0] else "" for f in fields]
                    output.append([stage, h, c, m, median(v), *stats, *extra])
        if "wsl" in hosts and "pve" in hosts:
            assert inventories[stage, "wsl"] == inventories[stage, "pve"]
    with open("results.csv", "w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        columns = [
            v
            for label in ["base", "bound", "lane_or_host"]
            for v in [f"vs_{label}_pct", f"wins_{label}", f"mad_{label}_pp"]
        ]
        writer.writerow(["stage", "host", "case", "mode", "median_ns", *columns, *fields])
        writer.writerows(output)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    report(sys.argv[1:] or HOSTS)
