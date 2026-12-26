"""Check the two archived trials and print per-case comparisons against base."""
import csv
import hashlib
import json
from collections import defaultdict
from math import comb
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
ROUNDS = {
    "page": 12, "callbacks": 16, "dynamic": 16, "steady": 32, "trace": 1,
    "resident": 6, "confirm": 24, "split": 16, "burst": 16, "single": 18,
    "callback": 24, "verify": 30,
}


def load(path):
    meta = json.loads((path / "environment.json").read_text())
    file = path / "raw.csv"
    assert hashlib.sha256(file.read_bytes()).hexdigest() == meta["raw_csv_sha256"]
    assert all(pair["base"] == pair["once"] for pair in meta["rust_controls"].values())
    groups = defaultdict(lambda: defaultdict(list))
    with file.open(newline="") as raw:
        for row in csv.DictReader(raw):
            key = row["suite"], row["case"], int(row["threads"])
            groups[key][row["variant"]].append(row)
    assert sum(len(x) for g in groups.values() for x in g.values()) == 4500
    assert {key[0] for key in groups} == set(ROUNDS)
    for row in extra_rows(path, "guard"):
        suite, case, n = row["suite"], row["case"], int(row["threads"])
        groups[suite, case, n][row["variant"]].append(row)
    assert sum(len(x) for g in groups.values() for x in g.values()) == 6310
    for (suite, case, n), group in groups.items():
        rounds = {"share": 18, "balance": 12, "loan": 20}.get(suite, ROUNDS.get(suite))
        if case in ("dense", "ends"):
            rounds = 6
        assert "base" in group
        for rows in group.values():
            assert [int(r["run"]) for r in rows] == list(range(1, rounds + 1))
            if suite == "steady":
                assert {int(r["phase"]) for r in rows} == set(range(32))
                assert all(0 <= int(r["t500"]) <= int(r["t250"]) <= int(r["samples"])
                           == 15872 * n for r in rows)
        for batch in zip(*group.values()):
            assert sorted(int(r["position"]) for r in batch) == list(range(1, len(group) + 1))
            assert len({(r["operations"], r["checksum"], r.get("phase")) for r in batch}) == 1
            if case == "latency":
                for r in batch:
                    times = [int(r[k]) for k in ("p50_ns", "p95_ns", "p99_ns", "p999_ns") if k in r]
                    assert times == sorted(times)
    return groups


def cost(row):
    if row["case"] == "latency":
        return int(row["p999_ns"])
    if row["case"] in ("dense", "ends"):
        return (int(row["idle_rss"]) - int(row["before_rss"])) / 2**20
    return int(row["elapsed_ns"]) / int(row["operations"])


def median_interval(pairs):
    """Two-sided order-statistic bounds, nominal coverage at least 95% under iid sampling."""
    values = sorted(100 * (x / y - 1) for x, y in pairs)
    n = len(values)
    tail = 0
    bounds = ""
    for i in range(n // 2):
        tail += comb(n, i)
        if tail * 40 > 2**n:
            break
        bounds = f"[{values[i]:+.1f}%, {values[-1-i]:+.1f}%]"
    return bounds


def report(path):
    groups = load(path)
    for (suite, case, n), group in sorted(groups.items()):
        if suite == "trace":
            continue
        base = list(map(cost, group["base"]))
        for variant, rows in group.items():
            values = list(map(cost, rows))
            pairs = list(zip(values, base))
            change = 100 * (median(x / y for x, y in pairs) - 1)
            wins = sum(x < y for x, y in pairs)
            print(suite, case, n, variant,
                  f"{median(values):.3f} {change:+.1f}% {wins}/{len(rows)}", median_interval(pairs))
            if suite == "steady":
                count = sum(int(r["samples"]) for r in rows)
                for key in ("t250", "t500"):
                    print("  per million", key, round(1e6 * sum(int(r[key]) for r in rows) / count, 1))
    for variant in ("base", "mid", "reserve"):
        rows = [groups["trace", f"refill{i}", 1][variant][0] for i in range(4)]
        refills = sum(int(v) for r in rows for k, v in r.items() if k.startswith("refills_"))
        print("trace", variant, "page searches", refills,
              "page returns", sum(int(r["page_returns"]) for r in rows),
              "small searches", sum(int(r["small_searches"]) for r in rows),
              "sweeps", sum(int(r["sweeps"]) for r in rows))


def extra_rows(path, name):
    meta = json.loads((path / "environment.json").read_text())
    file = path / (name + ".csv")
    assert hashlib.sha256(file.read_bytes()).hexdigest() == meta[name + "_csv_sha256"]
    with file.open(newline="") as raw:
        yield from csv.DictReader(raw)


def events(path):
    totals = defaultdict(int)
    counts = defaultdict(lambda: [0, 0, 0, 0])
    for row in extra_rows(path, "events"):
        flag = int(row["mask"])
        stage = "cold" if flag & 64 else "steady"
        window = row["window"]
        variant = row["variant"]
        phase = int(row["phase"])
        assert phase == (int(row["round"]) - 1) * 13 % 32
        values = [int(row[k]) for k in ("samples", "ge250", "ge500", "ge1000")]
        assert values == sorted(values, reverse=True) and values[-1] >= 0
        totals[variant, window, phase, stage] += values[0]
        for label in ("total", str(flag & 63)):
            bucket = counts[variant, window, stage, label]
            for i, value in enumerate(values):
                bucket[i] += value
    assert {k[0] for k in totals} == {"base", "mid", "share"}
    assert {k[1] for k in totals} == {"full", "before_touch"}
    assert len(totals) == 3 * 2 * 32 * 2
    for (_, _, _, stage), count in totals.items():
        assert count == (2048 if stage == "cold" else 63488)
    for key, values in sorted(counts.items()):
        print(*key, *values)


def sizes():
    totals = defaultdict(lambda: [0, 0, 0])
    bands = defaultdict(lambda: [0, 0, 0])
    requests = {}
    trace = defaultdict(int)
    with (ROOT / "size.csv").open() as f:
        for row in csv.DictReader(f):
            v, i, size = row["variant"], int(row["worker"]), int(row["bytes"])
            band = next(b for b in (512, 2048, 4608, 65536) if size <= b)
            stats = bands[v, i // 4, band]
            for j, name in enumerate(("requests", "misses", "lookups")):
                stats[j] += int(row[name])
            key = row["checksum"], row["requests"]
            assert requests.setdefault((i, size), key) == key
            trace[v, i] += int(row["requests"])
            cell = totals[v, i // 4]
            if size < 8192:
                cell[0] += int(row["misses"])
                cell[1] += int(row["lookups"])
            else:
                cell[2] += int(row["lookups"])
    assert len(trace) == 64 and set(trace.values()) == {507904}
    for key, values in sorted(totals.items()):
        print("sizes", *key, *values)
    for key, values in sorted(bands.items()):
        print("band", *key, *values)


if __name__ == "__main__":
    for platform in ("macos", "linux"):
        print(platform)
        report(ROOT / platform)
        events(ROOT / platform)
    sizes()
    for name in ("late-ascending", "late"):
        with (ROOT / (name + ".csv")).open() as f:
            rows = list(csv.DictReader(f))
            assert sorted(r["variant"] for r in rows) == ["base", "flex", "lend", "share"]
            for row in rows:
                bypass = row["variant"] == "share" and name == "late"
                expected = (4096, 4096) if bypass else (1, 0)
                assert (int(row["lookups"]), int(row["direct"])) == expected
                print(name, row["variant"], row["lookups"], row["direct"])
