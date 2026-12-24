"""Collect paired process timings and verify archived C metadata trials."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from trial import HERE, ROOT, MODES, build, prepare

sys.path.insert(0, str(ROOT / "benchmarks"))
import run

CASES = dict.fromkeys(run.C_ABI, MODES + ["mi", "je"])
CASES.update(dict.fromkeys(["hot", "small"], ["sized", "pad", "prefix", "slice"]))
SEED = 241224
FIELDS = ["round", "case", "position", "mode", "operations", "elapsed_ns", "checksum"]


def schedule(rounds):
    rng = random.Random(SEED)
    order = {}
    for r in range(rounds):
        for case in rng.sample(list(CASES), len(CASES)):
            modes = CASES[case]
            start = r % len(modes)
            if not start:
                order[case] = rng.sample(modes, len(modes))
            seq = order[case]
            for i, mode in enumerate(seq[start:] + seq[:start], 1):
                yield r + 1, case, i, mode


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    inputs = [HERE / "trial.py", HERE / "run_trial.py", ROOT / "checks/abi.c",
              ROOT / "checks/abi.sh", ROOT / "include/bomalloc.h", ROOT / "benchmarks/run.py",
              *sorted(HERE.glob("*.rs.in"))]
    return hashlib.sha256((run.digest() + "".join(map(digest, inputs))).encode()).hexdigest()


def record(work, out, rounds=16, scale=4):
    out.mkdir(parents=True, exist_ok=False)
    meta = dict(host=platform.system(), arch=platform.machine(), release=platform.release(),
                cpu=run.cpu_model(), cpus=os.cpu_count(), rounds=rounds, scale=scale, seed=SEED,
                rustc=subprocess.check_output(["rustc", "-V"], text=True).strip(),
                started=datetime.now(timezone.utc).isoformat(), source_sha256=sources(),
                binaries={n: digest(work / n) for n in MODES + ["control"]})
    if len(set(meta["binaries"].values())) != len(meta["binaries"]):
        raise ValueError("identical executables")
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MIMALLOC_", "MALLOC_", "_RJEM_", "JEMALLOC_", "DYLD_", "LD_PRELOAD", "Malloc"))}
    with (out / "raw.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
        writer.writeheader()
        for r, case, position, mode in schedule(rounds):
            if case not in run.C_ABI:
                program, allocator = "control", mode
            elif mode in MODES:
                program, allocator = mode, "bo"
            else:
                program, allocator = "base", mode
            cmd = [work / program, allocator, case, str(scale)]
            result = json.loads(subprocess.check_output(cmd, env=env, timeout=120))
            writer.writerow(dict(result, round=r, case=case, position=position, mode=mode))
    meta["raw_sha256"] = digest(out / "raw.csv")
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def report(out, verify=False):
    meta = json.loads((out / "environment.json").read_text())
    if verify and meta["source_sha256"] != sources():
        raise ValueError("source mismatch")
    if digest(out / "raw.csv") != meta["raw_sha256"] or meta["seed"] != SEED:
        raise ValueError("data or schedule changed")
    rounds, scale = meta["rounds"], meta["scale"]
    if rounds < 8 or rounds % 8 or scale <= 0:
        raise ValueError("unbalanced trial")
    groups = {(c, m): [] for c in CASES for m in CASES[c]}
    work = {}
    per_scale = {"c-hot": 2000000, "c-mixed": 262144, "c-resize": 65536,
                 "sqlite": 12000, "hot": 2000000, "small": 262144}
    with (out / "raw.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    expected = list(schedule(rounds))
    if len(rows) != len(expected):
        raise ValueError("incomplete trial")
    for row, key in zip(rows, expected):
        r, case, i, mode = key
        if [row[k] for k in FIELDS[:4]] != [str(r), case, str(i), mode]:
            raise ValueError("incorrect order")
        n, ns, checksum = (int(row[k]) for k in FIELDS[4:])
        if n != per_scale[case] * scale:
            raise ValueError("incorrect operation count")
        if case != "sqlite":
            expected_sum = 17 * n + (n * (n - 1) // 2 if case in run.C_ABI else 0)
            if checksum != expected_sum:
                raise ValueError("payload mismatch")
        if min(n, ns, checksum) <= 0 or work.setdefault(case, (n, checksum)) != (n, checksum):
            raise ValueError("invalid timing or different work")
        groups[case, mode].append(ns / n)
    binaries = meta["binaries"]
    if set(binaries) != set(MODES + ["control"]) or len(set(binaries.values())) != len(binaries):
        raise ValueError("missing or repeated binary")
    print(meta["host"], meta["arch"], len(rows), "samples")
    for case, modes in CASES.items():
        print(case, " ".join(f"{m}={median(groups[case, m]):.3f}" for m in modes))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--verify-source", action="store_true")
    args = parser.parse_args()
    if not args.check:
        if args.output.exists():
            parser.error("use a fresh output directory")
        with TemporaryDirectory(dir=ROOT) as directory:
            os.environ.pop("CARGO_TARGET_DIR", None)
            prepare(Path(directory))
            build(Path(directory))
            record(Path(directory), args.output)
    report(args.output, args.verify_source or not args.check)
