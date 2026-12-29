"""Validate and replay the paired follow-up without rebuilding native code."""

import csv
import json
import sys
from pathlib import Path
from statistics import median

from analyse import compare, read
from follow import schedule


def report(names):
    hashes = {}
    with open("follow.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["host", "case", "mode", "median_ns", "paired_pct", "faster", "MAD_pp"])
        for h in names:
            vals, hashes[h] = read(h, "follow", schedule)
            original = json.loads((Path(h) / "meta.json").read_text())
            assert original["hashes"].items() <= hashes[h].items()
            if h != "windows":
                probe = json.loads((Path(h) / "probe.json").read_text())
                assert all(hashes[h][p] == v for p, v in probe.items() if p.startswith("bin/"))
            for c in sorted({case for case, _ in vals}):
                b = vals[c, "base"]
                line = f"{h} {c:<13} {median(b):6.2f}"
                for m in ["base", "arith"] if "/" in c else ["base", "split", "resume"]:
                    v = vals[c, m]
                    assert len(v) == 12
                    met = compare(v, b)
                    out.writerow([h, c, m, *met])
                    if m != "base":
                        line += f" {m} {met[1]:+.1f}({met[2]})"
                print(line)
    if "wsl" in hashes and "pve" in hashes:
        assert hashes["wsl"] == hashes["pve"]


if __name__ == "__main__":
    report(sys.argv[1:] or ["mac", "lima", "windows", "wsl", "pve"])
