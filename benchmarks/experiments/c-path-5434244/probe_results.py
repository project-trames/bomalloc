"""Recheck recorded controls and size-order probes and regenerate probe.csv."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from analyse import compare
from probe import MODES, D, schedule, sha


def read(host):
    directory = Path(host)
    manifest = json.loads((directory / "probe.json").read_text())
    manifest = {k.replace("\\", "/"): v for k, v in manifest.items()}
    raw = directory / "probe.jsonl"
    assert manifest.pop(raw.as_posix()) == sha(raw)
    rows = [json.loads(s) for s in raw.read_text().splitlines()]
    assert [r["key"] for r in rows] == list(schedule())
    values = defaultdict(list)
    for row in rows:
        _, case, _, mode = row["key"]
        n = {"hot": 8000000, "small": 1048576}.get(case, 4194304)
        assert row["operations"] == n and row["checksum"] == n * 17
        assert row["elapsed_ns"] > 0
        values[case, mode].append(row["elapsed_ns"] / n)
    return values, manifest


def report(names):
    hashes = {}
    with open("probe.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["host", "case", "mode", "median_ns", "paired_pct", "faster", "MAD_pp"])
        for h in names:
            vals, hashes[h] = read(h)
            for case in sorted({c for c, _ in vals}):
                diagnostic = case in ("hot", "small")
                ref = "prefix" if diagnostic else "base"
                line = f"{h} {case:<10}"
                for m in D if diagnostic else MODES:
                    v = vals[case, m]
                    assert len(v) == (12 if diagnostic else 10)
                    met = compare(v, vals[case, ref])
                    out.writerow([h, case, m, *met])
                    line += f" {m} {met[0]:.2f}({met[1]:+.1f})"
                print(line)
    if "wsl" in hashes and "pve" in hashes:
        assert hashes["wsl"] == hashes["pve"]


if __name__ == "__main__":
    report(sys.argv[1:] or ["mac", "lima", "windows", "wsl", "pve"])
