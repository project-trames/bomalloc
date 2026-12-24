#!/usr/bin/env python3
"""Compare Linux hosted allocation with and without bounded THP hints."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import lab
import run

OPTIONS = ["ordinary", "default"]
DEPTHS = ["ordinary", "depth3", "default", "depth15"]
PATTERNS = ("none", "sparse", "dense", "fade", "late")
RUNS = {mib << 20: 504 // (mib * 16 + 1) for mib in (2, 4, 8, 16)}
PLAN = {
    "mapping": (DEPTHS, [f"{n}/{c}" for n in (64, 4096) for c in PATTERNS]),
    "regions": (OPTIONS, [f"{n}/{c}" for n, count in RUNS.items()
                          for c in (PATTERNS if count > 1 else PATTERNS[:3])]),
    "remote": (DEPTHS, [f"{w}/{s}" for w in (1, 4) for s in (1, 2, 4, 8)]),
    "control": (OPTIONS, ["hot/1", "mixed/4", "bulk/4", "striped/4", "shuffled/4",
                           "small-random/4", "latency/4", "churn/1", "large/1",
                           "large-random/1", "large-random/4"]),
}
SEGMENT = 2 << 20
SCALE = 4


def digest():
    files = (Path(__file__), Path(lab.__file__), Path(run.__file__))
    return hashlib.sha256("".join(map(lab.hash_file, files)).encode()).hexdigest()


def build(folder):
    target = Path(os.environ.get("BOMALLOC_BENCH_TARGET", ROOT / "target")).resolve()
    binaries = ("allocator-lab", "bomalloc-compare")
    hashes = {}
    # Compile all four variants from the same copy. Only the two depth
    # experiments change the hosted limit. Never patch the working tree.
    work = folder / "source"
    shutil.copytree(ROOT.parent / "crates", work / "crates")
    bench = work / "benchmarks"
    shutil.copytree(ROOT / "src", bench / "src")
    for name in ("Cargo.toml", "Cargo.lock"):
        shutil.copy2(ROOT.parent / name, work)
        shutil.copy2(ROOT / name, bench)
    host = work / "crates/bomalloc/src/host.rs"
    source = host.read_text()
    original = "const GROWTH_LIMIT: u8 = 7;"
    if source.count(original) != 1:
        raise ValueError("unexpected growth limit")
    for version in DEPTHS:
        limit = {"depth3": 3, "depth15": 15}.get(version, 7)
        host.write_text(source.replace(original, f"const GROWTH_LIMIT: u8 = {limit};"))
        path = folder / version
        path.mkdir()
        flags = ["--no-default-features"] if version == "ordinary" else []
        subprocess.run(["cargo", "build", "--locked", "--release", "--features", "lab",
                        "--bin", binaries[0], "--bin", binaries[1], "--target-dir", target,
                        "-j", "3", *flags], cwd=bench, check=True)
        hashes[version] = {}
        for name in binaries:
            shutil.copy2(target / "release" / name, path)
            hashes[version][name] = lab.hash_file(path / name)
    return hashes


def trial(path, group, case):
    a, b = case.split("/")
    if group == "control":
        return lab.launch(path / "bomalloc-compare", "bo", a, b, SCALE)
    if group in ("mapping", "regions"):
        return lab.launch(path / "allocator-lab", group, b, a, SCALE)
    return lab.launch(path / "allocator-lab", group, "default", a, int(b))


def policy():
    root = Path("/sys/kernel/mm/transparent_hugepage")
    result = {}
    for name in ("enabled", "defrag", "hpage_pmd_size", "hugepages-2048kB/enabled"):
        try:
            result[name] = (root / name).read_text().strip()
        except OSError:
            result[name] = None
    return result


def execute(out, rounds, cpu):
    if platform.system() != "Linux":
        raise ValueError("record on Linux with /proc/self/smaps_rollup")
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "samples.jsonl"
    if raw.exists():
        raise FileExistsError("use a fresh directory")
    meta = dict(schema=2, revision=run.digest(), scripts=digest(), rounds=rounds,
                scale=SCALE, seed=lab.SEED, host=platform.system(), arch=platform.machine(),
                cpu=cpu or run.cpu_model(), cpus=os.cpu_count(), os_release=platform.release(),
                page_bytes=mmap.PAGESIZE, rustflags=os.getenv("RUSTFLAGS", ""), thp=policy(),
                rustc=subprocess.check_output(["rustc", "-V"], text=True, cwd=ROOT).strip(),
                started_utc=datetime.now(timezone.utc).isoformat())
    # A build is never interleaved with timed samples.
    with TemporaryDirectory(dir=ROOT / "target") as tmp:
        folder = Path(tmp)
        meta["binaries"] = build(folder)
        with raw.open("x") as f:
            for r, g, c, i, v in lab.schedule(PLAN, rounds, lab.SEED):
                row = trial(folder / v, g, c)
                row.update(group=g, case=c, round=r, order=i, mode=v)
                print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
    if meta["revision"] != run.digest() or meta["scripts"] != digest() or meta["thp"] != policy():
        raise ValueError("source or THP policy changed during recording")
    meta.update(raw_sha256=lab.hash_file(raw), ended_utc=datetime.now(timezone.utc).isoformat())
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def validate(row):
    n = row["operations"]
    g, case = row["group"], row["case"]
    if row.get("counts") or "counters" in row or row["elapsed_ns"] <= 0 or n <= 0:
        raise ValueError("invalid timing")
    if g == "control":
        if case.startswith("latency") and not (
                0 < row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["p999_ns"]):
            raise ValueError("missing latency sample")
        return
    if g == "remote":
        lab.validate(row)
        scale = int(case.split("/")[1])
        if n != 262144 * scale or row["checksum"] != n or not (
                0 < row["reserved_freed"] <= row["reserved_before"]):
            raise ValueError("unexpected transfer size")
        return
    stride, pattern = case.split("/")
    if g == "regions" and int(stride) in RUNS:
        per_region = RUNS[int(stride)]
        expected, reserved = per_region * SCALE, SCALE * 504 * 65536
        dense, sparse = int(stride) // 4096, int(stride) >> 20
        writes = {"dense": n * dense, "none": 0, "sparse": n * sparse,
                  "fade": SCALE * (dense + (per_region - 1) * sparse),
                  "late": SCALE * (sparse + (per_region - 1) * dense)}
    elif g == "mapping" and stride in ("64", "4096"):
        per_slice = 32768 // int(stride)
        slices = 63 * 8 * SCALE
        expected, reserved = slices * per_slice, 8 * SCALE * SEGMENT
        writes = {"dense": n, "none": 0, "sparse": slices,
                  "fade": 5 * 63 * (per_slice - 1) + slices, "late": n - 4 * 63 * per_slice}
    else:
        raise ValueError("unknown density case")
    if (n != expected or row["writes"] != writes[pattern]
            or row["checksum"] != n + writes[pattern] or row["free_ns"] <= 0
            or row["combined_ns"] != row["elapsed_ns"] + row["free_ns"]):
        raise ValueError("density mismatch")
    points = row["points"]
    if g == "regions" and points["freed"]["reserved"] != 504 * 65536:
        raise ValueError("unexpected retained regions")
    if (points["before"]["reserved"] or points["final"]["reserved"]
            or points["full"]["reserved"] != reserved
            or not 0 <= points["freed"]["reserved"] <= points["full"]["reserved"]
            or any(p["rss"] <= 0 or not 0 <= p["thp"] <= p["rss"] for p in points.values())):
        raise ValueError("unexpected mapping lifecycle")


def read(out, verify=False):
    meta = json.loads((out / "environment.json").read_text())
    raw = out / "samples.jsonl"
    if (meta["host"] != "Linux" or meta["schema"] != 2 or meta["scale"] != SCALE
            or meta["rounds"] < 4 or meta["rounds"] % 4 or meta["seed"] != lab.SEED
            or meta["raw_sha256"] != lab.hash_file(raw)):
        raise ValueError("invalid experiment or changed samples")
    for name in ("allocator-lab", "bomalloc-compare"):
        if len({meta["binaries"][v][name] for v in DEPTHS}) != len(DEPTHS):
            raise ValueError("identical growth variants")
    if verify and (meta["revision"] != run.digest() or meta["scripts"] != digest()):
        raise ValueError("source mismatch")
    data = iter(map(json.loads, raw.read_text().splitlines()))
    trials, counts = defaultdict(list), {}
    for task in lab.schedule(PLAN, meta["rounds"], meta["seed"]):
        row = next(data, {})
        if tuple(row.get(k) for k in ("round", "group", "case", "order", "mode")) != task:
            raise ValueError("incomplete or reordered measurements")
        validate(row)
        _, g, c, _, v = task
        if counts.setdefault((g, c), row["operations"]) != row["operations"]:
            raise ValueError("mismatched operation counts")
        trials[g, c, v].append(row)
    if next(data, None) is not None:
        raise ValueError("extra sample")
    return meta, trials


def delta(t, field):
    return median((r["points"]["full"][field] - r["points"]["before"][field])
                  / 1048576 for r in t)


def report(out, verify):
    meta, trials = read(out, verify)
    print(meta["arch"], meta["thp"])
    print("group case mode ns/op rMAD% faster_rounds combined_ns/op RSS_MiB THP_MiB retained_MiB P99_ns")
    for g, (modes, cases) in PLAN.items():
        for c in cases:
            for v in modes:
                t = trials[g, c, v]
                wins = sum(a["elapsed_ns"] < b["elapsed_ns"]
                           for a, b in zip(t, trials[g, c, OPTIONS[0]]))
                combined = round(lab.estimate(t, "combined_ns")[0], 2) if g != "control" else "-"
                rss, thp, held = "-", "-", "-"
                if g in ("mapping", "regions"):
                    rss, thp = (round(delta(t, name), 2) for name in ("rss", "thp"))
                    held = median(r["points"]["freed"]["reserved"] / 1048576 for r in t)
                if g == "remote":
                    held = median(r["reserved_freed"] / 1048576 for r in t)
                p99 = median(r["p99_ns"] for r in t) if c.startswith("latency") else "-"
                print(g, c, v, *(round(x, 2) for x in lab.estimate(t)), wins, combined, rss, thp, held, p99)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--rounds", type=int, default=12)
    cli.add_argument("--cpu")
    cli.add_argument("--verify-source", action="store_true")
    cli.add_argument("--report-only", action="store_true")
    args = cli.parse_args()
    if not args.report_only:
        if args.rounds < 4 or args.rounds % 4:
            cli.error("choose a positive multiple of four rounds")
        (ROOT / "target").mkdir(exist_ok=True)
        execute(args.output, args.rounds, args.cpu)
    report(args.output, args.verify_source)
