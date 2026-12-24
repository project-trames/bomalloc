"""Time two hosted builds and separately replay four mixed traces with counters."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
import run

ROUNDS, SCALE, SEED = 12, 4, 241224
MODES = ["before", "after"]
CASES = [(c, n) for c, n in run.CASES if c in {
    "hot", "mixed", "latency", "small-random", "boundaries", "medium", "medium-random",
    "remote", "handoff", "fanout", "json", "tree", "messages", "idle-workers", "idle-mixed",
    *run.C_ABI}]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runner():
    return sha(Path(__file__)), sha(run.ROOT / "run.py")


def record(out, control, before, after, probe):
    bins = dict(before=before.resolve(), after=after.resolve())
    out.mkdir(parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MIMALLOC_", "MALLOC_", "_RJEM_", "JEMALLOC_", "DYLD_", "LD_PRELOAD", "Malloc"))}
    meta = dict(schema=2, os=platform.system(), arch=platform.machine(), os_release=platform.release(),
                cpus=os.cpu_count(), page_bytes=mmap.PAGESIZE, rustflags=os.getenv("RUSTFLAGS", ""),
                rustc=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                started=datetime.now(timezone.utc).isoformat(), cases=CASES,
                seed=SEED, rounds=ROUNDS, scale=SCALE, runner_sha256=runner(),
                source_sha256=[run.digest(control.resolve() / "benchmarks"), run.digest()],
                binary_sha256={k: run.binary_hashes(v, ["bo"]) for k, v in bins.items()},
                probe_sha256=sha(probe))
    with (out / "raw.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, run.KEYS, lineterminator="\n")
        writer.writeheader()
        for r, (case, n), order, mode in run.schedule(CASES, ROUNDS, SEED, MODES):
            cmd = run.command(bins[mode], "bo", case, n, SCALE)
            row = json.loads(subprocess.check_output(cmd, env=env, timeout=120))
            writer.writerow(dict(row, round=r, case=case, threads=n, order=order, allocator=mode))
    traces = {mode: [json.loads(subprocess.check_output(
        [probe.resolve(), mode, str(i), str(SCALE)], env=env, timeout=120)) for i in range(4)]
        for mode in ("fixed", "reserve")}
    (out / "traces.json").write_text(json.dumps(traces, indent=2) + "\n")
    meta.update(raw_sha256=sha(out / "raw.csv"), traces_sha256=sha(out / "traces.json"))
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def report(out, verify=False):
    meta = json.loads((out / "environment.json").read_text())
    if (meta["schema"], meta["rounds"], meta["scale"], meta["seed"], meta["cases"]) != (
            2, ROUNDS, SCALE, SEED, list(map(list, CASES))):
        raise ValueError("unexpected trial configuration")
    if verify and (meta["source_sha256"][1] != run.digest() or meta["runner_sha256"] != list(runner())):
        raise ValueError("trial source mismatch")
    hashes = meta["binary_sha256"]
    if len(set(meta["source_sha256"])) != 2 or any(
            hashes["before"][b] == hashes["after"][b] for b in ("bomalloc-compare", "c-api", "app-bo")):
        raise ValueError("expected different builds")
    groups = run.read_samples(out, meta, MODES)
    if not meta["raw_sha256"] or sha(out / "traces.json") != meta["traces_sha256"]:
        raise ValueError("changed trace data")
    traces = json.loads((out / "traces.json").read_text())
    if len(traces["fixed"]) != 4 or len(traces["reserve"]) != 4:
        raise ValueError("missing trace")
    for fixed, reserve in zip(traces["fixed"], traces["reserve"]):
        if any(fixed[k] != reserve[k] for k in ("checksum", "operations", "requests")):
            raise ValueError("different traces")
        for t, limit in [(fixed, 1600), (reserve, 3648)]:
            if (t["operations"] != 131072 * SCALE or len(t["requests"]) != 4 or len(t["refills"]) != 4
                    or not all(0 <= a <= b for a, b in zip(t["refills"], t["requests"]))
                    or any(t[key][0] <= 0 for key in ("before", "idle", "trimmed"))
                    or not 0 <= t["page_returns"] <= sum(t["requests"]) <= t["operations"]
                    or not 0 <= t["cached"] <= t["capacity"] <= limit * 1024
                    or not 0 <= t["idle_cached"] <= t["idle_capacity"] <= limit * 1024):
                raise ValueError("invalid counts or cache capacity")
    print(out, "medians, median paired change, rounds faster/lower")
    for c, n in CASES:
        def metric(r):
            if c in run.MEMORY:
                return (r["idle"] - r["before"]) / 2**20
            if c == "latency":
                return r["p999_ns"]
            return r["elapsed_ns"] / r["operations"]
        a, b = [[metric(r) for r in groups[c, n, mode]] for mode in MODES]
        change = median(y / x - 1 for x, y in zip(a, b)) if min(a) > 0 else float("nan")
        print(f"{c}/{n} {median(a):.2f} {median(b):.2f} {change:+.1%} {sum(y<x for x,y in zip(a,b))}")
    for mode, rows in traces.items():
        counts = [sum(col) for col in zip(*(r["refills"] for r in rows))]
        idle = median((r["idle"][0] - r["before"][0]) / 2**20 for r in rows)
        print(mode, "refills", counts, "page returns", sum(r["page_returns"] for r in rows),
              "sweeps", sum(r["sweeps"] for r in rows), f"median idle RSS growth {idle:.2f} MiB")
    return meta


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--verify-source", action="store_true")
    p.add_argument("--record", nargs=4, type=Path, metavar=("CONTROL_TREE", "BEFORE", "AFTER", "PROBE"))
    args = p.parse_args()
    if args.record:
        record(args.out, *args.record)
    report(args.out, args.verify_source)
