"""Check all schedules and Rust artifacts, then rebuild the paired comparisons."""

import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

import scope
import extended
import follow
import native
import rust_tail
from audit_lanes import check_row
from audit import HOSTS, ns, paired

FIELDS = [
    "reserved",
    "rust",
    "ffi",
    "capacity",
    "same",
    "first",
    "last",
    "requested",
    "capacity_sum",
]
MIB = 1 << 20


def verify_meta(path, modes, reference):
    meta = json.loads((path / "meta.json").read_text())
    assert meta["end"] > meta["start"] and set(meta["checks"]) == set(modes)
    for m in modes:
        check = meta["checks"][m]
        assert check["heaps"] == [2 * MIB, 2 * MIB, (2 if m == "base" else 4) * MIB]
        obj = check["rust_rlib"]
        assert set(obj) == {"bomalloc", "bomalloc_core"}
        assert reference.setdefault("rust", obj) == obj
        raw = (json.dumps(obj, sort_keys=True) + "\n").encode()
        assert hashlib.sha256(raw).hexdigest() == meta["binaries"][f"bin/{m}/rust.json"]
    return meta


def read(data, sha, keys, stage):
    assert scope.sha(data) == sha, data
    rows = [json.loads(line) for line in data.read_text().splitlines()]
    assert [r["key"] for r in rows] == list(keys), data
    proofs = {}
    table = defaultdict(list)
    for row in rows:
        _, c, _, m = row["key"]
        check_row(row)
        n = row["operations"]
        proof = n, row.get("checksum")
        assert proofs.setdefault(c, proof) == proof
        if c in scope.DUAL or c.startswith("c-"):
            assert row["checksum"] == 17 * n + n * (n - 1) // 2
        if c in scope.DUAL:
            assert n == (1 << 22 if stage == "native" else 1 << 20)
            a, b = row["rust"], row["ffi"]
            if m == "base" and stage != "native":
                assert a == b == row["reserved"] > 0
            else:
                assert a + b == row["reserved"] > 0
                assert (a > 0) == (c in ("rust-only", "alternate"))
                assert (b > 0) == (c != "rust-only")
        elif c in ("saw", "large-saw"):
            assert row["same"] == 2 * n
        elif c in ("edge64", "over64"):
            assert row["reserved"] == (64 * MIB + 4096 if c == "edge64" else 0)
        elif c == "chain":
            assert row["capacity"] == 128
        elif c == "sqlite":
            assert proof == (24000, 252551276)
        elif c in ("c-mixed", "c-resize"):
            assert n == {"c-mixed": 1 << 23 if stage == "long" else 1 << 19, "c-resize": 1 << 17}[c]
        elif c in ("hot1", "mixed4", "small-random4", "latency4"):
            assert n == (1 << 23 if stage == "tail" else (4000000 if c == "hot1" else 1 << 20))
        table[c, m].append(row)
    return table


def summary(out, stage, h, table, modes):
    assert all(len(v) == 12 for v in table.values())
    print(stage, h, 12 * len(table))
    for c in sorted({k[0] for k in table}):
        for m in modes:
            values = table[c, m]
            v = ns(values, c)
            comparisons = []
            for ref in modes[:3]:
                comparisons.extend(paired(v, ns(table[c, ref], c)))
            out.append(
                [
                    stage,
                    h,
                    c,
                    m,
                    median(v),
                    modes[1],
                    modes[2],
                    *comparisons,
                    *[median(r[k] for r in values) if k in values[0] else "" for k in FIELDS],
                ]
            )


def report(hosts, archive=False):
    if archive:
        assert Path("mac/both.json").is_file()
        assert Path("extra/mac-repeat/meta.json").is_file()
    results = []
    inventories = {}
    for h in hosts:
        ref = {}
        suite = None
        primary = None
        for stage in ["main", "extra"] + (
            ["repeat"] if h == "mac" and Path("extra/mac-repeat").exists() else []
        ):
            path = (
                Path(h)
                if stage == "main"
                else Path("extra") / (h if stage == "extra" else h + "-repeat")
            )
            modes, plans = (
                (scope.MODES, scope.cases) if stage == "main" else (follow.SECOND, follow.focus)
            )
            meta = verify_meta(path, modes, ref)
            suite = meta["suite"]
            assert suite == ref.setdefault("suite", suite)
            if archive:
                assert suite == (h != "windows")
            if stage == "main":
                primary = meta["binaries"]
            assert primary.items() <= meta["binaries"].items()
            if stage == "repeat":
                assert meta["binaries"] == inventories["extra", h]
            inventories[stage, h] = meta["binaries"]
            table = read(
                path / "samples.jsonl", meta["sha256"], scope.order(suite, modes, plans), stage
            )
            summary(results, stage, h, table, modes)
        path = Path(h)
        info = json.loads((path / "native.json").read_text())
        assert len(info["consumer"]) == 64
        assert info["rust"] == ref["rust"]["bomalloc"]
        inventories["native", h] = info["consumer"]
        t = read(path / "native.jsonl", info["sha256"], native.schedule(), "native")
        summary(results, "native", h, t, native.MODES)
        if h in ("mac", "lima") and suite:
            sha = (path / "extended.sha256").read_text().strip()
            t = read(path / "extended.jsonl", sha, extended.schedule(), "long")
            summary(results, "long", h, t, follow.SECOND)
        if suite:
            binaries = inventories["extra", h]
            cand = {
                binaries[f"bin/{m}/bomalloc-compare"]
                for m in ("own", "direct", "pages", "carry", "limit")
            }
            assert len(cand) == 1
        if h in ("pve", "wsl") and suite:
            t = read(
                path / "tail.jsonl",
                (path / "tail.sha256").read_text().strip(),
                rust_tail.schedule(),
                "tail",
            )
            summary(results, "tail", h, t, list(rust_tail.VERSIONS))

            def doubles(mode):
                a = ns(t["latency4", mode], "latency4")
                b = ns(t["latency4", mode + "2"], "latency4")
                return [(x + y) / 2 for x, y in zip(a, b)]

            print(
                h, "paired p99.9 with repeated controls", paired(doubles("pages"), doubles("base"))
            )
        if h == "mac" and (path / "both.json").is_file():
            both = json.loads((path / "both.json").read_text())
            for mode in ("base", "pages"):
                b = both[mode]
                assert (b["rows"], b["bytes"]) == (8192, 149722)
                assert b["both"] == [2 * MIB] * 2
                for key in ("before", "closed", "end"):
                    assert b[key] == [2 * MIB, 2 * MIB if mode == "base" else 0]
    if {"wsl", "pve"} <= set(hosts):
        for stage in ["main", "extra", "native"]:
            assert inventories[stage, "wsl"] == inventories[stage, "pve"]
    if archive:
        assert 12 * len(results) == 12288
    with open("results.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        cols = [
            k for x in ["base", "ref2", "ref3"] for k in [f"vs_{x}_pct", f"wins_{x}", f"mad_{x}_pp"]
        ]
        w.writerow(["stage", "host", "case", "mode", "median_ns", "ref2", "ref3", *cols, *FIELDS])
        w.writerows(results)
    print("timed processes", 12 * len(results))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    report(sys.argv[1:] or HOSTS, archive=len(sys.argv) == 1)
