#!/usr/bin/env python3
"""Run isolated, interleaved allocator comparisons or regenerate a report."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics as stats
import subprocess

ROOT = Path(__file__).resolve().parent
NAMES = ["bo", "mi", "je", "sys"]
CASES = [("tiny", 1), ("hot", 1), ("page", 1), ("bulk", 1),
         ("mixed", 1), ("mixed", 2), ("mixed", 4), ("mixed", 8),
         ("latency", 1), ("latency", 4), ("medium", 1), ("aligned", 1),
         ("zero", 1), ("resize", 1), ("large", 1), ("large-random", 1),
         ("remote", 1), ("remote", 4), ("striped", 4), ("handoff", 2),
         ("fanout", 5), ("fanin", 5), ("ring", 4), ("churn", 1),
         ("burst", 1), ("pinned", 1)]
KEYS = ["case", "threads", "round", "order", "allocator", "operations",
        "elapsed_ns", "p50_ns", "p99_ns", "before", "full", "freed", "idle",
        "trimmed", "final", "fp_before", "fp_full", "fp_freed", "fp_idle", "fp_trimmed", "fp_final"]


def digest():
    h = hashlib.sha256()
    for base in [ROOT.parent / "crates/bomalloc-core", ROOT.parent / "crates/bomalloc", ROOT]:
        for path in [base / "Cargo.toml", *sorted((base / "src").glob("*.rs"))]:
            h.update(path.read_bytes())
    h.update((ROOT / "Cargo.lock").read_bytes())
    return h.hexdigest()


def run(args):
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    binary = ROOT / "target/release/bomalloc-compare"
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MIMALLOC_", "MALLOC_", "_RJEM_", "JEMALLOC_", "DYLD_", "LD_PRELOAD", "Malloc"))}
    selected = [(c, n) for c, n in CASES if not args.cases or c in args.cases]
    if args.cases and set(args.cases) - {c for c, _ in selected}:
        raise ValueError("unknown case")
    if args.rounds < 1 or args.scale < 1:
        raise ValueError("rounds and scale must be positive")
    subprocess.run(["cargo", "build", "--release", "--locked", "-j", "3"], cwd=ROOT, check=True)
    metadata = {"os": platform.system(), "arch": platform.machine(),
                "os_release": platform.release(), "cpus": os.cpu_count(),
                "rustc": subprocess.check_output(["rustc", "-V"], text=True).strip(),
                "scale": args.scale, "rounds": args.rounds, "seed": args.seed,
                "source_sha256": digest(), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                "cases": selected}
    rng = random.Random(args.seed)
    with (out / "raw.csv").open("x", newline="") as raw:
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        writer = csv.DictWriter(raw, KEYS, lineterminator="\n")
        writer.writeheader()
        for r in range(args.rounds):
            cases = selected[:]
            rng.shuffle(cases)
            for case, n in cases:
                order = NAMES[:]
                rng.shuffle(order)
                for i, allocator in enumerate(order):
                    result = subprocess.check_output(
                        [str(binary), allocator, case, str(n), str(args.scale)],
                        text=True, env=env, timeout=120)
                    row = json.loads(result)
                    writer.writerow(dict(row, case=case, threads=n, round=r+1,
                                         order=i+1, allocator=allocator))
                    raw.flush()
            print(f"{out.name} completed round {r+1}/{args.rounds}", flush=True)
    if digest() != metadata["source_sha256"]:
        raise RuntimeError("allocator or workload source changed during run")


def report(out):
    meta = json.loads((out / "environment.json").read_text())
    groups = {}
    with (out / "raw.csv").open() as raw:
        for row in csv.DictReader(raw):
            key = (row["case"], int(row["threads"]), row["allocator"])
            groups.setdefault(key, []).append({k: int(v) for k, v in row.items()
                                               if v and k not in ("case", "allocator")})
    lines = [f"# {meta['os']} {meta['arch']} allocator comparison", "",
             f"{meta['rounds']} independent processes per cell, scale {meta['scale']}. "
             "See [raw measurements](raw.csv) and [environment](environment.json).",
             "", "## Median elapsed nanoseconds per operation", "",
             "Lower is better. Relative throughput divides the competitor's time by "
             "bomalloc's time. A value above 1 means bomalloc ran faster.", "",
             "| Case | Threads | bomalloc | mimalloc | jemalloc | System | vs mi | vs je | bo MAD % |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    latency = ["", "## Sampled mixed-operation latency in nanoseconds", "",
               "Median of each process's percentiles. Timing includes clock overhead.", "",
               "| Threads | Allocator | p50 | p99 |", "| ---: | --- | ---: | ---: |"]
    memory = ["", "## Resident growth over process baseline in MiB", "",
              "Sampled after touching 64 MiB, after freeing, after 200 ms idle, "
              "after explicit trim and after releasing survivors and trimming again. "
              "RSS can include reclaimable pages.", "",
              "| Case | Allocator | Full | Freed | Idle | Trim | Final |",
              "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    footprint = []
    for case, n in meta["cases"]:
        cells = [groups[case, n, a] for a in NAMES]
        for rows in cells:
            assert sorted(r["round"] for r in rows) == list(range(1, meta["rounds"] + 1))
        if case in ("pinned", "burst"):
            for a, rows in zip(NAMES, cells):
                values = [stats.median((r[k] - r["before"]) / 2**20 for r in rows)
                          for k in ("full", "freed", "idle", "trimmed", "final")]
                memory.append(f"| {case} | {a} | " + " | ".join(f"{v:.2f}" for v in values) + " |")
                if rows[0].get("fp_before", 0):
                    if not footprint:
                        footprint = ["", "## Darwin physical footprint growth in MiB", "",
                                     "Sampled using proc_pid_rusage at the same points as RSS.", "",
                                     memory[5], memory[6]]
                    values = [stats.median((r["fp_" + k] - r["fp_before"]) / 2**20 for r in rows)
                              for k in ("full", "freed", "idle", "trimmed", "final")]
                    footprint.append(f"| {case} | {a} | " + " | ".join(f"{v:.2f}" for v in values) + " |")
            continue
        assert len({r["operations"] for cell in cells for r in cell}) == 1
        costs = [[r["elapsed_ns"] / r["operations"] for r in rows] for rows in cells]
        bo, mi, je, sys = [stats.median(cost) for cost in costs]
        mad = stats.median(abs(x - bo) for x in costs[0]) * 100 / bo
        lines.append(f"| {case} | {n} | {bo:.2f} | {mi:.2f} | {je:.2f} | {sys:.2f} | "
                     f"{mi/bo:.2f}× | {je/bo:.2f}× | {mad:.1f} |")
        if case == "latency":
            for a, rows in zip(NAMES, cells):
                p50, p99 = [stats.median(r[k] for r in rows) for k in ("p50_ns", "p99_ns")]
                latency.append(f"| {n} | {a} | {p50:.0f} | {p99:.0f} |")
    (out / "README.md").write_text("\n".join(lines + latency + memory + footprint) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=7)
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    if not args.report_only:
        run(args)
    report(args.output)
