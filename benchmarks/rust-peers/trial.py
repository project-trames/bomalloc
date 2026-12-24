"""Balanced Rust-only comparison using the main benchmark workloads."""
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

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
import run

NAMES = ["bo", "ferroc", "talc"]
CASES = [(c, n) for c, n in run.CASES if c not in run.C_ABI]
ROUNDS, SCALE, SEED = 6, 4, 1729


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source():
    files = [ROOT / "Cargo.toml", ROOT / "Cargo.lock", ROOT / "trial.py",
             ROOT.parent / "run.py", *sorted((ROOT / "src").rglob("*.rs"))]
    return hashlib.sha256((run.digest() + "".join(map(sha, files))).encode()).hexdigest()


def record(out, cpu):
    target = ROOT / "target"
    subprocess.run(["cargo", "build", "--release", "--bins", "--locked",
                    "--target-dir", target], cwd=ROOT, check=True)
    directory = target / "release"
    bins = ["rust-peers"] + ["app-" + a for a in NAMES]
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MALLOC_", "DYLD_", "LD_PRELOAD", "Malloc"))}
    meta = dict(schema=2, os=platform.system(), arch=platform.machine(), cpu=cpu or run.cpu_model(),
                os_release=platform.release(), cpus=os.cpu_count(), page_bytes=mmap.PAGESIZE,
                rustc=subprocess.check_output(["rustc", "-V"], cwd=ROOT, text=True).strip(),
                rustflags=os.getenv("RUSTFLAGS", ""), started=datetime.now(timezone.utc).isoformat(),
                rounds=ROUNDS, scale=SCALE, seed=SEED, cases=CASES, allocators=NAMES,
                source_sha256=source(), binary_sha256={b: sha(run.executable(directory, b)) for b in bins})
    out.mkdir(parents=True, exist_ok=False)
    with (out / "raw.csv").open("x", newline="") as raw:
        writer = csv.DictWriter(raw, run.KEYS, lineterminator="\n")
        writer.writeheader()
        for r, (case, n), order, name in run.schedule(CASES, ROUNDS, SEED, NAMES):
            cmd = run.command(directory, name, case, n, SCALE)
            if case not in run.APPS:
                cmd[0] = run.executable(directory, "rust-peers")
            row = json.loads(subprocess.check_output(cmd, env=env, timeout=180))
            writer.writerow(dict(row, round=r, case=case, threads=n, order=order, allocator=name))
            raw.flush()
    meta["raw_sha256"] = sha(out / "raw.csv")
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def report(out, verify):
    meta = json.loads((out / "environment.json").read_text())
    if (meta["schema"], meta["allocators"], meta["cases"], meta["rounds"], meta["scale"], meta["seed"]) != (
            2, NAMES, list(map(list, CASES)), ROUNDS, SCALE, SEED):
        raise ValueError("unexpected configuration")
    if not meta["raw_sha256"] or (verify and source() != meta["source_sha256"]):
        raise ValueError("missing data hash or mismatched source")
    groups = run.read_samples(out, meta, NAMES)
    lines = [f'# {meta["os"]} {meta["arch"]} · {meta["cpu"]}', '',
             '[Raw samples](raw.csv) · [Environment](environment.json) · [Method](../README.md)']
    for title, suite in [*list(run.SUITES.items())[:3], ("Idle RSS increase (MiB)", run.MEMORY)]:
        lines.extend(["", "## " + title, "", "Median ns/op except latency (sampled p99.9 ns) and idle RSS (MiB).",
                      "", "| Workload | Threads | bomalloc | ferroc | talc |",
                      "| --- | ---: | ---: | ---: | ---: |"])
        for case, n in CASES:
            if case not in suite:
                continue
            def cost(row):
                if case == "latency":
                    return row["p999_ns"]
                if case in run.MEMORY:
                    return (row["idle"] - row["before"]) / 2**20
                return row["elapsed_ns"] / row["operations"]
            values = [median(map(cost, groups[case, n, a])) for a in NAMES]
            lines.append(f"| {case} | {n} | " + " | ".join(f"{x:.2f}" for x in values) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--cpu")
    p.add_argument("--check", action="store_true")
    p.add_argument("--verify-source", action="store_true")
    args = p.parse_args()
    if not args.check:
        record(args.out, args.cpu)
    body = report(args.out, args.verify_source)
    path = args.out / "README.md"
    if args.check:
        if body != path.read_text():
            raise ValueError("report mismatch")
    else:
        path.write_text(body)
    print(args.out, len(CASES) * len(NAMES) * ROUNDS, "samples verified")
