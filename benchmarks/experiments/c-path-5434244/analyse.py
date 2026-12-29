import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median as med

from run_matrix import MODES, schedule, sha


def read(name, study="samples", plan=schedule):
    meta = json.loads(
        (Path(name) / ("meta.json" if study == "samples" else study + ".json")).read_text()
    )
    raw = Path(name) / (study + ".jsonl")
    assert sha(raw) == meta["sha256"]
    rows = list(map(json.loads, raw.read_text().splitlines()))
    assert [r["key"] for r in rows] == list(plan(name == "windows"))
    values = defaultdict(list)
    checks = {}
    for r in rows:
        _, c, _, a = r["key"]
        proof = r["operations"], r.get("checksum")
        assert checks.setdefault(c, proof) == proof and r["elapsed_ns"] > 0 and r["operations"] > 0
        if c.isdigit() or "/" in c:
            n = 4194304 if c == "0" or "/" in c else 8000000
            assert r["operations"] == n and r["checksum"] == n * 17
        if c == "batch64":
            assert r["operations"] == 2097152 and r["checksum"] == r["operations"] * 46
        if c == "latency4":
            assert 0 <= r["p50_ns"] <= r["p95_ns"] <= r["p99_ns"] <= r["p999_ns"]
        values[c, a].append(r["p999_ns"] if c == "latency4" else r["elapsed_ns"] / r["operations"])
    print(name, len(rows), round(meta["end"] - meta["start"]), "seconds")
    return values, meta["hashes"]


def compare(v, b):
    assert len(b) == len(v) and min(b) > 0
    d = [100 * (x / y - 1) for x, y in zip(v, b)]
    mid = med(d)
    return [med(v), mid, sum(x < 0 for x in d), med(abs(x - mid) for x in d)]


def report(names):
    hashes = {}
    with open("metrics.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["host", "case", "mode", "median_ns", "paired_pct", "faster", "MAD_pp"])
        for h in names:
            vals, hashes[h] = read(h)
            print("case   base(ns)  " + " ".join("%10s" % m for m in MODES[1:]))
            for c in [
                "16",
                "64",
                "112",
                "113",
                "256",
                "0",
                "batch64",
                "c-hot",
                "c-mixed",
                "c-resize",
                "sqlite",
                "hot1",
                "mixed4",
                "small-random4",
                "latency4",
            ]:
                if (c, "base") not in vals:
                    continue
                b = vals[c, "base"]
                line = f"{c:10} {med(b):7.2f}"
                for m in MODES:
                    v = vals[c, m]
                    assert len(v) == 10
                    met = compare(v, b)
                    out.writerow([h, c, m, *met])
                    if m != "base":
                        line += " %+.1f(%d)" % (met[1], met[2])
                print(line)
    if "wsl" in hashes and "pve" in hashes:
        assert hashes["wsl"] == hashes["pve"]


if __name__ == "__main__":
    report(sys.argv[1:] or ["mac", "lima", "windows", "wsl", "pve"])
