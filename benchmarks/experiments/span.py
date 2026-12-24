#!/usr/bin/env python3
"""Large contiguous allocations and a fixed 128 MiB backing at four spacings."""
import argparse
from collections import defaultdict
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
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import lab
import run

MIB = 1 << 20
SEGMENTS = 64
SPANS = ["128", "4096", "65536", "1048576"]
STRIDES = ["64", "4096", "131072", "1048576"]
WIDE = ["64", "256", "1024", "4097", "16384", "65536"]


def plan(host):
    groups = {"wide": (run.NAMES, WIDE[:2] if host == "Windows" else WIDE),
              "spread": (SPANS, STRIDES)}
    if host == "Linux":
        groups["policy"] = (["ordinary", "noreserve"], WIDE)
    return groups


def digest():
    files = (Path(__file__), Path(lab.__file__), Path(run.__file__))
    return hashlib.sha256("".join(map(lab.hash_file, files)).encode()).hexdigest()


def build():
    target = Path(os.environ.get("BOMALLOC_BENCH_TARGET", ROOT / "target")).resolve()
    subprocess.run(["cargo", "build", "--locked", "--release", "--features", "lab",
                    "--bin", "address-span", "--target-dir", target, "-j", "3"],
                   check=True, cwd=ROOT)
    return run.executable(target / "release", "address-span")


def execute(out, rounds, cpu):
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "samples.jsonl"
    if raw.exists():
        raise FileExistsError("use a fresh directory")
    host = platform.system()
    meta = dict(schema=1, revision=run.digest(), scripts=digest(), rounds=rounds,
                seed=lab.SEED, host=host, arch=platform.machine(), cpu=cpu or run.cpu_model(),
                cpus=os.cpu_count(), os_release=platform.release(), page_bytes=mmap.PAGESIZE,
                rustflags=os.getenv("RUSTFLAGS", ""),
                rustc=subprocess.check_output(["rustc", "-V"], text=True, cwd=ROOT).strip(),
                started_utc=datetime.now(timezone.utc).isoformat())
    if host == "Linux":
        for name in ("overcommit_memory", "overcommit_ratio"):
            meta[name] = (Path("/proc/sys/vm") / name).read_text().strip()
        meta["mem_total_kib"] = int(next(line.split()[1] for line in
            Path("/proc/meminfo").read_text().splitlines() if line.startswith("MemTotal:")))
    exe = build()
    meta["binary"] = lab.hash_file(exe)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("Malloc", "MALLOC_", "DYLD_", "LD_PRELOAD", "MIMALLOC_", "_RJEM_", "JEMALLOC_"))}
    with raw.open("x") as f:
        for r, group, case, pos, mode in lab.schedule(plan(host), rounds, lab.SEED):
            args = [case, mode] if group == "spread" else [mode, case]
            row = json.loads(subprocess.check_output([exe, group, *args], env=env,
                                                     text=True, timeout=180))
            row.update(group=group, case=case, mode=mode, round=r, order=pos)
            validate(row, host)
            print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
    if (meta["revision"] != run.digest() or meta["scripts"] != digest()
            or meta["binary"] != lab.hash_file(exe)):
        raise ValueError("source or executable changed during recording")
    meta.update(raw_sha256=lab.hash_file(raw), ended_utc=datetime.now(timezone.utc).isoformat())
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def validate(row, host):
    group, size, status = row["group"], int(row["case"]), row["status"]
    if group == "spread":
        span = int(row["mode"]) * MIB
        if row["span"] != span:
            raise ValueError("wrong address span")
        if status == "unavailable" and row.get("error") and "cycle_ns" not in row:
            return
        n = SEGMENTS * ((2 * MIB - 32768) // size)
        if (status != "ok" or row["segments"] != SEGMENTS or row["active_bytes"] != 128 * MIB
                or row["bytes"] != size or row["objects"] != n or row["workers"] != 4
                or row["reads"] != n * ((262144 + n - 1) // n)
                or row["checksum"] != 17 * row["reads"]
                or not span - 2 * MIB < row["object_span"] <= span
                or row["cycle_ns"] != row["free_ns"] + row["refill_ns"]
                or any(row[k + "_ns"] <= 0 for k in
                       ("map", "fill", "read", "free", "refill", "collect", "unmap",
                        "split_free", "alloc_only", "write_only"))):
            raise ValueError("unexpected spread or segment lifecycle")
        points = ("before", "prepared", "full", "released")
    else:
        if row["bytes"] != size * MIB or row["alloc_ns"] < 0:
            raise ValueError("request mismatch")
        if status == "declined" and "cycle_ns" not in row:
            return
        if (status != "ok" or row["writes"] != 128 or row["reads"] != 131072
                or row["checksum"] != 8454144 or min(row["read_ns"], row["touch_ns"]) <= 0
                or row["free_ns"] < 0
                or row["cycle_ns"] != row["alloc_ns"] + row["touch_ns"] + row["free_ns"]):
            raise ValueError("bad contiguous allocation")
        points = ("before", "allocated", "full", "freed")
    for name in points:
        point = row["points"][name]
        if point["rss"] <= 0 or (host == "Darwin" and point["footprint"] <= 0):
            raise ValueError("missing physical memory sample")


def read(out, verify=False):
    meta = json.loads((out / "environment.json").read_text())
    raw = out / "samples.jsonl"
    if (meta["host"] not in ("Linux", "Windows", "Darwin") or meta["schema"] != 1
            or meta["rounds"] < 4 or meta["rounds"] % 4 or meta["seed"] != lab.SEED
            or meta["raw_sha256"] != lab.hash_file(raw)):
        raise ValueError("invalid experiment or changed samples")
    if verify and (meta["revision"] != run.digest() or meta["scripts"] != digest()):
        raise ValueError("source mismatch")
    data = iter(map(json.loads, raw.read_text().splitlines()))
    trials = defaultdict(list)
    for task in lab.schedule(plan(meta["host"]), meta["rounds"], meta["seed"]):
        row = next(data, {})
        if tuple(row.get(k) for k in ("round", "group", "case", "order", "mode")) != task:
            raise ValueError("incomplete or reordered measurements")
        validate(row, meta["host"])
        _, group, case, _, mode = task
        trials[group, case, mode].append(row)
    if next(data, None) is not None:
        raise ValueError("extra trial")
    return meta, trials


def stats(rows, field="cycle_ns", scale=1):
    values = [r[field] / (r[scale] if isinstance(scale, str) else scale) for r in rows]
    mid = median(values)
    return mid, 100 * median(abs(x-mid) for x in values) / mid if mid else 0


def delta(rows, point, key="rss"):
    return median((r["points"][point][key] - r["points"]["before"][key]) / MIB
                  for r in rows)


def report(out, verify):
    meta, trials = read(out, verify)
    for group, (modes, cases) in plan(meta["host"]).items():
        spread = group == "spread"
        metrics = ([("fill_ns", "objects"), ("free_ns", "objects"),
                    ("refill_ns", "objects"), ("alloc_only_ns", "objects"),
                    ("write_only_ns", "objects"), ("read_ns", "reads")]
                   if spread else [("alloc_ns", 1000), ("touch_ns", 1000),
                                   ("free_ns", 1000), ("read_ns", "reads")])
        print("group case mode ok", "cycle_ns/object rMAD% fill free refill alloc_only write_only" if spread
              else "cycle_us rMAD% alloc touch free", "read_ns RSS_MiB footprint_MiB")
        for case in cases:
            for mode in modes:
                rows = [r for r in trials[group, case, mode] if r["status"] == "ok"]
                if not rows:
                    print(group, case, mode, "0", "unavailable" if spread else "declined")
                    continue
                values = [*stats(rows, scale="objects" if spread else 1000),
                          *(stats(rows, name, scale)[0] for name, scale in metrics),
                          delta(rows, "prepared" if spread else "full")]
                if meta["host"] == "Darwin":
                    values.append(delta(rows, "prepared" if spread else "full", "footprint"))
                print(group, case, mode, len(rows), *[round(x, 2) for x in values])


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
        execute(args.output, args.rounds, args.cpu)
    report(args.output, args.verify_source)
