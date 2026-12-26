"""Verify the A/A/B schedule and print wall-time ratios as percentages."""
import csv
import hashlib
import json
from collections import defaultdict
from math import comb, sqrt
from pathlib import Path
from statistics import median
from trial import CASES, ROUNDS, schedule


def describe(ratios):
    values = sorted((x - 1) * 100 for x in ratios)
    n = len(values)
    # Largest two-sided order statistic with nominal >=95% coverage for iid rounds.
    i = max(i for i in range(n // 2)
            if sum(comb(n, j) for j in range(i+1)) * 40 <= 2 ** n)
    return f"{median(values):+.2f}% [{values[i]:+.2f}, {values[-i-1]:+.2f}]"


def analyze(path):
    results = defaultdict(dict)
    signatures = {}
    with path.open(newline="") as raw:
        rows = list(csv.DictReader(raw))
    actual = []
    for row in rows:
        n, case, label = int(row["round"]), row["case"], row["label"]
        actual.append((n, case, int(row["position"]), label))
        sig = tuple(int(row[key]) for key in ("operations", "checksum", "trace"))
        assert signatures.setdefault(case, sig) == sig
        cost = int(row["elapsed_ns"]) / sig[0]
        assert cost > 0
        results[case, n][label] = cost
    assert actual == list(schedule())
    assert signatures["sqlite"] == signatures["dyn-sqlite"] == (48000, 505102552, 0)
    assert signatures["replay"][2] != 0
    print("case, median base ns/op, median once ns/op, once / sqrt(base * control), "
          "control / base, once / base, wins, 30-round half medians")
    for case in CASES:
        blocks = [results[case, i] for i in range(1, ROUNDS + 1)]
        baseline = [r["base"] for r in blocks]
        once = [r["once"] for r in blocks]
        ab = [r["once"] / r["base"] for r in blocks]
        aa = [r["control"] / r["base"] for r in blocks]
        both = [r["once"] / sqrt(r["base"] * r["control"]) for r in blocks]
        halves = [(median(both[a:a+30]) - 1) * 100 for a in (0, 30)]
        print(f"{case:12} {median(baseline):8.3f} {median(once):8.3f} "
              f"{describe(both):24} {describe(aa):24} {describe(ab):24} "
              f"{sum(x < 1 for x in both)}/{ROUNDS} "
              f"{halves[0]:+.2f}% {halves[1]:+.2f}%")


if __name__ == "__main__":
    path = Path(__file__).with_name("trial.csv")
    meta = path.with_name("hashes.json")
    if meta.is_file():
        hashes = json.loads(meta.read_text())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes["trial.csv"]
        for name in ("client", "burst"):
            assert hashes[f"bin/base-lib/{name}"] == hashes[f"bin/once-lib/{name}"]
    analyze(path)
