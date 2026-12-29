"""Validate raw process results, reproduce within-round comparisons."""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

import follow
import run

HOSTS = ["mac", "lima", "windows", "wsl", "pve"]
CASES = run.COMMON + run.EXTRA
STUDIES = ["samples", "follow", "unified", "shared", "trim", "hint"]


def read(host, study):
    root = Path(host)
    raw = root / (study + ".jsonl")
    meta = json.loads((root / ("meta.json" if study == "samples" else study + ".json")).read_text())
    assert run.sha(raw) == meta["sha256"]
    rows = list(map(json.loads, raw.read_text().splitlines()))
    if study == "samples":
        plan = run.plan()
    else:
        plan = follow.plan(["base", "marker" if study == "follow" else study])
    assert [r["key"] for r in rows] == list(plan)
    values = defaultdict(list)
    reserves = defaultdict(list)
    for row in rows:
        _, group, case, _, mode = row["key"]
        n = {
            "hot": 4194304,
            "handoff": 131072,
            "batch": 1048576,
            "resize": 131072,
            "huge": 512,
            "direct": 512,
        }.get(case, 2097152)
        assert row["operations"] == n and row["checksum"] == n * 17
        assert row["elapsed_ns"] > 0 and row["reserved"] >= 0
        key = (group, case, mode)
        values[key].append(row["elapsed_ns"] / n)
        reserves[key].append(row["reserved"])
    return values, reserves, meta["binaries"]


def check_shrink(host):
    total = {"base": 256, "shared": 256 * 131072, "trim": 256 * 4096, "hint": 256 * 16}
    requests = [63, 64, 65, 4096, 4097, 8192, 131071, 131072, 131073]
    classes = [64, 64, 80, 4096, 4608, 8192, 131072, 131072, 131073]
    for mode, expected in total.items():
        with (Path(host) / f"shrink-{mode}.csv").open() as f:
            rows = [(r["item"], int(r["bytes"])) for r in csv.DictReader(f)]
        assert rows[:-3] == list(zip(map(str, requests), requests if mode == "base" else classes))
        assert [k for k, _ in rows[-3:]] == ["before", "after", "usable_sum"]
        assert rows[-1][1] == expected and all(v > 0 for _, v in rows[-3:])


def report(hosts):
    inventory = {}
    with open("results.csv", "w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(
            [
                "host",
                "study",
                "group",
                "case",
                "mode",
                "median_ns",
                "paired_pct",
                "faster",
                "MAD_pp",
                "reserved_snapshot_median",
            ]
        )
        for h in hosts:
            check_shrink(h)
            previous = {}
            for study in STUDIES:
                vals, res, hashes = read(h, study)
                assert previous.items() <= hashes.items()
                inventory[h, study] = previous = hashes
                for key in sorted(vals):
                    group, c, m = key
                    ref = "base" if group == "abi" else "prefix"
                    a, b = vals[key], vals[group, c, ref]
                    assert len(a) == len(b) == 12
                    changes = [100 * (x / y - 1) for x, y in zip(a, b)]
                    delta = median(changes)
                    wins = sum(x < 0 for x in changes)
                    mad = median(abs(x - delta) for x in changes)
                    out.writerow(
                        [h, study, group, c, m, median(a), delta, wins, mad, median(res[key])]
                    )
            print(h, "1152 + 5 * 336 records verified")
    if "wsl" in hosts and "pve" in hosts:
        for study in STUDIES:
            assert inventory["wsl", study] == inventory["pve", study]


if __name__ == "__main__":
    report(sys.argv[1:] or HOSTS)
