"""Aggregate the verified samples without rounding before comparisons."""

import collections, json
from pathlib import Path
from audit import med

data = json.loads(Path("data.json").read_text())


def group(host, category):
    out = {}
    for h, g, c, n, k, a, m, d, l, t, v in data:
        if (h, g) == (host, category):
            out.setdefault((c, n, k), {})[a] = m, v
    return out


def changes(host, g):
    for (c, n, k), items in sorted(group(host, g).items()):
        a, b = ("bo", "old") if g == "cache" else ("abort", "unwind")
        x, X = items[a]
        y, Y = items[b]
        if k not in ("ns/op", "p999", "idle", "full"):
            continue
        v = (
            [(i / j - 1) * 100 for i, j in zip(X, Y)]
            if k not in ["idle", "full"]
            else [i - j for i, j in zip(X, Y)]
        )
        yield c, n, k, x, y, med(v), sum(i < 0 for i in v)


def wins(host):
    counts = collections.Counter()
    closest = 0
    pairs = collections.defaultdict(collections.Counter)
    speed = group(host, "speed")
    for key, r in speed.items():
        best = min(x[0] for x in r.values())
        counts.update(a for a, x in r.items() if x[0] == best)
        closest += r["bo"][0] <= best * 1.05
        for a, x in r.items():
            if a != "bo":
                ratio = r["bo"][0] / x[0]
                pairs[a]["W" if ratio < 0.95 else "L" if ratio > 1.05 else "T"] += 1
    return len(speed), counts, closest, pairs
