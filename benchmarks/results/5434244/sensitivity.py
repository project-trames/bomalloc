"""Summarize the separate Windows diagnostic without changing main rankings."""

import collections, csv, itertools, json, statistics
from pathlib import Path

med = statistics.median
env, *rows = map(json.loads, Path("sensitivity.jsonl").read_text().splitlines())
assert len(rows) == 720
assert env["selected"] & env["initial"] == env["selected"]
assert len([1 for i, c, v in env["cpus"] if env["selected"] & (1 << i)]) == 8
cells = collections.defaultdict(dict)
cases = [("mixed", 2), ("mixed", 4), ("mixed", 8), ("latency", 4), ("bulk", 4)]
modes = ["default", "physical"]
for r in rows:
    c, n, i, m, a = r["key"]
    assert r["operations"] == n * (2097152 if c == "bulk" else 524288)
    v = r["p999_ns"] if c == "latency" else r["elapsed_ns"] / r["operations"]
    assert v > 0 and i not in cells[c, n, m, a]
    cells[c, n, m, a][i] = v
with open("sensitivity.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(
        [
            "case",
            "threads",
            "mask",
            "allocator",
            "metric",
            "median",
            "MAD",
            "min",
            "max",
            "n",
        ]
    )
    for (c, n), m, a in itertools.product(cases, modes, ["bo", "old", "rp"]):
        x = cells[c, n, m, a]
        assert sorted(x) == list(range(1, 25))
        v = x.values()
        mid = med(v)
        w.writerow(
            [
                c,
                n,
                m,
                a,
                "p999_ns" if c == "latency" else "ns/op",
                mid,
                med(abs(t - mid) for t in v),
                min(v),
                max(v),
                len(v),
            ]
        )
for c, n in cases:
    for m in modes:
        b, o, r = (cells[c, n, m, a] for a in ["bo", "old", "rp"])
        print(
            c,
            n,
            m,
            *[
                (
                    round(med(x.values()), 2),
                    round(med(abs(v - med(x.values())) for v in x.values()), 2),
                )
                for x in [b, o, r]
            ],
            round(med(100 * (b[i] / o[i] - 1) for i in b), 1)
        )
