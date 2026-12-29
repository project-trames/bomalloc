"""Verify raw process records and derive per-cell medians."""

import sys, json, csv, collections, statistics
from pathlib import Path
import matrix
from matrix import run, span, lab

if not __debug__:
    raise RuntimeError("Enable assertions when auditing")
med = statistics.median
hosts = dict(mac="Darwin", lima="Linux", windows="Windows", wsl="Linux", pve="Linux")
names = dict(
    mac="macOS · M6",
    lima="Lima · M6",
    windows="Windows · i7",
    wsl="WSL2 · i7",
    pve="PVE · J4105",
)
labels = dict(
    bo="bomalloc",
    mi="mimalloc",
    je="jemalloc",
    sn="snmalloc",
    rp="rpmalloc",
    sys="System",
    ferroc="ferroc",
    talc="talc",
)


def audit(name):
    d = Path(name)
    env = json.loads((d / "environment.json").read_text())
    raw = d / "samples.jsonl"
    assert env["sha256"] == lab.hash_file(raw) and env["scale"] == 4
    rows = list(map(json.loads, raw.read_text().splitlines()))
    plan = list(matrix.plan(hosts[name]))
    assert len(rows) == len(plan)
    work = {}
    cells = collections.defaultdict(list)
    for r, (key, _) in zip(rows, plan):
        assert r["key"] == list(key), (r, key)
        group, c, n, i, j, a = key
        if group in ("wide", "spread", "policy"):
            assert (group, c, a) == (r["group"], r["case"], r["mode"])
            span.validate(r, hosts[name])
        else:
            if c in run.MEMORY:
                assert all(r[p] > 0 for p in run.POINTS)
                assert 0 <= r["kept"] < r["requested"]
                if name == "mac":
                    assert all(r["fp_" + p] > 0 for p in run.POINTS)
                proof = r["requested"], r["kept"]
            else:
                assert r["elapsed_ns"] > 0 and r["operations"] > 0
                if group == "ffi" or c in run.APPS or c in run.C_ABI:
                    assert r["checksum"] > 0
                if c == "latency":
                    assert (
                        0 <= r["p50_ns"] <= r["p95_ns"] <= r["p99_ns"] <= r["p999_ns"]
                    )
                proof = r["operations"], r.get("checksum")
            assert work.setdefault((c, n), proof) == proof, (name, key, proof)
        cells[group, c, n, a].append(r)
    print(
        name,
        len(rows),
        round(env["end"] - env["start"]),
        collections.Counter(r.get("status") for r in rows),
    )
    for (g, c, n, a), cell in cells.items():
        if g == "main":
            count = 6 if c in run.C_ABI else 8
            assert sorted(r["key"][4] for r in cell) == list(range(1, count + 1))
        if g in ("cache", "ffi"):
            assert sorted(r["key"][4] for r in cell) == [1] * 4 + [2] * 4
    return cells


def metrics(c, r):
    if c in run.MEMORY:
        return {p: (r[p] - r["before"]) / 2**20 for p in run.POINTS[1:]}
    if c == "latency":
        return {k: r[k + "_ns"] for k in ["p50", "p95", "p99", "p999"]}
    if "status" not in r:
        return {"ns/op": r["elapsed_ns"] / r["operations"]}
    if r["status"] != "ok":
        return {}
    spread = r["group"] == "spread"
    den = r["objects"] if spread else 1000
    unit = "ns" if spread else "µs"
    parts = (
        ["cycle", "free", "fill", "refill", "alloc_only", "write_only"]
        if spread
        else ["cycle", "alloc", "free", "touch"]
    )
    return {
        **{k + " " + unit: r[k + "_ns"] / den for k in parts},
        "read ns": r["read_ns"] / r["reads"],
        "RSS MiB": (r["points"]["full"]["rss"] - r["points"]["before"]["rss"]) / 2**20,
    }


def table(name):
    for (g, c, n, a), rows in audit(name).items():
        series = [metrics(c, r) for r in rows if r.get("status", "ok") == "ok"]
        group = (
            ("memory" if c in run.MEMORY else "tail" if c == "latency" else "speed")
            if g == "main"
            else g
        )
        for k in series[0] if series else ["unavailable"]:
            v = [r[k] for r in series]
            m = med(v) if v else None
            mad = med(abs(x - m) for x in v) if v else None
            yield [name, group, c, n, k, a, m, mad, len(v), len(rows), v]


if __name__ == "__main__":
    selected = sys.argv[1:] or list(hosts)
    data = [r for s in selected for r in table(s)]
    if {"wsl", "pve"} <= set(selected):
        assert (
            json.loads(Path("wsl/environment.json").read_text())["hashes"]
            == json.loads(Path("pve/environment.json").read_text())["hashes"]
        )
    with open("summary.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(
            "host group case threads metric allocator median MAD valid total".split()
        )
        w.writerows(r[:-1] for r in data)
    Path("data.json").write_text(json.dumps(data, separators=(",", ":")))
