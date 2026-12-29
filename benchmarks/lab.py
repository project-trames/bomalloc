#!/usr/bin/env python3
"""Reproduce allocator mechanism experiments in balanced, isolated processes."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import random
import shutil
from statistics import median
import subprocess

import run

ROOT = Path(__file__).resolve().parent
GROUPS = {
    "roles": (["default", "arena-only", "flush", "collect"], ["dense", "mixed", "sparse"]),
    "huge": (["default", "flush", "collect"], ["single-24", "repeat-24", "repeat-48", "growth-24"]),
    "order": (["immediate", "batched"], ["linear", "1", "4", "16", "64", "random"]),
    "line": (["immediate", "batched"], ["word", "adjacent", "separate"]),
    "remote": (["default", "deferred"], ["1", "4"]),
    "packets": (["channel", "default", "deferred"], ["1", "4", "16", "64", "random"]),
    "layout": (["raw", "prefix", "abi"], [
        "mixed", "boundary", "near4k", "16", "48", "64", "128", "512",
        "4080", "4081", "4096", "4097", "4368", "8192", "query", "resize", "sqlite"]),
}
SEED = 409627
KEYS = ("operations", "checksum", "trace", "sqlite_checksum")


def schedule(groups, rounds, seed):
    orders = {}
    rng = random.Random(seed)
    for r in range(rounds):
        for name in rng.sample(list(groups), len(groups)):
            modes, cases = groups[name]
            if r % len(modes) == 0:
                for case in cases:
                    orders[name, case] = rng.sample(modes, len(modes))
            for case in rng.sample(cases, len(cases)):
                order = orders[name, case]
                shift = r % len(order)
                for i, mode in enumerate(order[shift:] + order[:shift]):
                    yield r + 1, name, case, i + 1, mode


def hash_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(path, cwd=ROOT, features=("counts", "lab")):
    path.mkdir(exist_ok=True, parents=True)
    target = Path(os.environ.get("BOMALLOC_BENCH_TARGET", ROOT / "target")).resolve()
    for feature in features:
        subprocess.run(["cargo", "build", "--release", "--locked", "--bin", "allocator-lab",
                        "--features", feature, "--target-dir", target, "-j", "3"],
                       check=True, cwd=cwd)
        shutil.copy2(run.executable(target / "release", "allocator-lab"), run.executable(path, feature))


def launch(exe, name, mode, case, scale):
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("Malloc", "MALLOC_", "DYLD_", "LD_PRELOAD", "MIMALLOC_", "_RJEM_", "JEMALLOC_"))}
    result = subprocess.check_output([exe, name, mode, case, str(scale)], text=True,
                                     timeout=180, env=env)
    return json.loads(result)


def execute(args):
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    if (out / "samples.jsonl").exists():
        raise FileExistsError("use a new output directory")
    groups = {k: GROUPS[k] for k in args.groups}
    before = run.digest()
    binary = ROOT / "target/lab"
    build(binary)
    meta = dict(schema=1, groups=list(groups), seed=SEED, rounds=args.rounds, scale=args.scale,
                source_sha256=before, runner_sha256=hash_file(Path(__file__)),
                binary_sha256={k:hash_file(run.executable(binary, k)) for k in ["counts", "lab"]},
                cpu=args.cpu or run.cpu_model(), os=platform.system(), arch=platform.machine(),
                os_release=platform.release(), cpus=os.cpu_count(), page_bytes=mmap.PAGESIZE,
                started_utc=datetime.now(timezone.utc).isoformat(), rustflags=os.getenv("RUSTFLAGS", ""),
                rustc=subprocess.check_output(["rustc", "-V"], text=True, cwd=ROOT).strip())
    with (out / "samples.jsonl").open("x") as f:
        for feature, rounds in [("counts", 1), ("lab", args.rounds)]:
            for r, name, case, i, mode in schedule(groups, rounds, SEED):
                row = launch(run.executable(binary, feature), name, mode, case, args.scale)
                if row["counts"] != (feature == "counts"):
                    raise ValueError("diagnostic/timed executable mismatch")
                row.update(group=name, mode=mode, case=case, order=i, round=r)
                print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
    if before != run.digest():
        raise RuntimeError("sources changed during experiment")
    meta.update(samples_sha256=hash_file(out / "samples.jsonl"),
                ended_utc=datetime.now(timezone.utc).isoformat())
    (out / "environment.json").write_text(json.dumps(meta, indent=2) + "\n")


def read(out, verify_source=False):
    meta = json.loads((out / "environment.json").read_text())
    if meta["schema"] != 1 or meta["rounds"] < 1 or not 1 <= meta["scale"] <= 16:
        raise ValueError("invalid experiment metadata")
    if not meta["groups"] or len(set(meta["groups"])) != len(meta["groups"]):
        raise ValueError("empty or repeated group")
    if meta["binary_sha256"]["lab"] == meta["binary_sha256"]["counts"]:
        raise ValueError("timing and diagnostic builds must differ")
    if verify_source and (meta["source_sha256"] != run.digest() or
                          meta["runner_sha256"] != hash_file(Path(__file__))):
        raise ValueError("source or runner mismatch")
    raw = out / "samples.jsonl"
    if hash_file(raw) != meta["samples_sha256"]:
        raise ValueError("samples changed")
    rows = iter(map(json.loads, raw.read_text().splitlines()))
    groups = {k:GROUPS[k] for k in meta["groups"]}
    checks, diagnostics, timings = {}, {}, defaultdict(list)
    for counted, rounds in [(True, 1), (False, meta["rounds"])]:
        for r, name, case, i, mode in schedule(groups, rounds, meta["seed"]):
            row = next(rows, {})
            key = (name, case, mode)
            if tuple(row.get(k) for k in ("round","group","case","order","mode","counts")) != (
                    r, name, case, i, mode, counted):
                raise ValueError(f"missing or misplaced trial {key}")
            signature = tuple(row.get(k) for k in KEYS)
            if row["operations"] < 1 or not row.get("checksum") or checks.setdefault((name, case), signature) != signature:
                raise ValueError(f"workload mismatch {key}")
            validate(row)
            if counted:
                if any(k.endswith("_ns") for k in row):
                    raise ValueError("instrumented time")
                diagnostics[key] = row
            else:
                if row.get("elapsed_ns", 0) <= 0 or "sizes" in row or "counters" in row:
                    raise ValueError("invalid timing")
                timings[key].append(row)
    if next(rows, None) is not None:
        raise ValueError("extra samples")
    if "layout" in groups:
        for case in GROUPS["layout"][1]:
            abi = diagnostics["layout", case, "abi"]
            prefix = diagnostics["layout", case, "prefix"]["sizes"]
            if "buffered_limit" not in abi:  # Historical all-prefix runs.
                if prefix != abi["sizes"]:
                    raise ValueError(f"prefix and ABI paths differ for {case}")
                continue
            raw = diagnostics["layout", case, "raw"]["sizes"]
            # Moves depend on retained capacity. Check the complete logical
            # traffic and fresh allocation classes independently of moves.
            fields = ("n", "allocs", "resizes", "queries", "frees")
            if not len(raw) == len(prefix) == len(abi["sizes"]):
                raise ValueError(f"layout length sets differ for {case}")
            for r, p, a in zip(raw, prefix, abi["sizes"]):
                if any(not r[k] == p[k] == a[k] for k in fields):
                    raise ValueError(f"layout traffic differs for {case}")
                expected = r if a["n"] <= abi["buffered_limit"] else p
                if any(a[k] != expected[k] for k in ("stride", "pages")):
                    raise ValueError(f"ABI storage class differs for {case}")
    return meta, diagnostics, timings


def validate(row):
    name, case, mode = (row[k] for k in ("group", "case", "mode"))
    n = row["operations"]
    if name == "layout":
        if not row.get("trace") or (case == "sqlite" and not row.get("sqlite_checksum")):
            raise ValueError("missing trace signature")
        if row["counts"]:
            sizes = row["sizes"]
            def extra(n):
                return 0 if mode == "raw" or (mode == "abi" and n <= row.get("buffered_limit", 0)) else 16
            if not sizes or any(s["stride"] < s["n"] + extra(s["n"]) for s in sizes):
                raise ValueError("invalid storage classification")
            if sum(s["allocs"] - s["frees"] for s in sizes) != 0:
                raise ValueError("allocation imbalance")
            fields = {"query": ("queries",), "sqlite": ("allocs","resizes","queries","frees")}
            if sum(s[k] for s in sizes for k in fields.get(case, ("allocs",))) != n:
                raise ValueError("trace length mismatch")
    if name in ("order", "line", "remote") and not row["counts"]:
        if row["refill_ns"] <= 0 or row["combined_ns"] != row["elapsed_ns"] + row["refill_ns"]:
            raise ValueError("missing reissue measurement")
    if name in ("order", "line", "packets") and not row["counts"]:
        if row["p99_batch_ns"] <= 0 or row["batch_per_worker"] != (128 if name == "line" else 256):
            raise ValueError("invalid batch timing")
    if name in ("order", "line", "remote", "packets") and row["counts"]:
        c = row["counters"]
        if mode == "channel":
            if any(c.values()):
                raise ValueError("allocator work in channel control")
        elif mode == "immediate":
            if c["pending"] or c["published"] != n:
                raise ValueError("expected direct publication")
        elif c["pending"] != n or not 0 < c["published"] <= n or not 0 < c["peak"] <= 16:
            raise ValueError("invalid publication counts")
        if name in ("order", "line") and (c["drained"] != n or c["released"]):
            raise ValueError("fixed arena lost or remapped objects")
    if name in ("roles", "huge"):
        points = row["points"]
        if points["final"]["reserved"] or points["idle"]["live"] or points["idle"]["rss"] <= 0:
            raise ValueError("retention lifecycle incomplete")
        if mode == "collect" and points["idle"]["reserved"]:
            raise ValueError("idle collection left an unowned mapping")
        if name == "roles" and row["counts"]:
            idle = points["idle"]
            if idle["cached"] > idle["capacity"] or idle["capacity"] > 4*1600*1024:
                raise ValueError("cache capacity exceeded")


def estimate(rows, key="elapsed_ns"):
    values = [r[key] / r["operations"] for r in rows]
    mid = median(values)
    return mid, 100 * median(abs(x-mid) for x in values) / mid if mid else 0


def report(out, verify_source):
    meta, counts, samples = read(out, verify_source)
    for name in meta["groups"]:
        modes, cases = GROUPS[name]
        print(name, *modes, "(ns/op, relative MAD in percent)")
        for case in cases:
            print(case, *["%.2f (%.1f%%)" % estimate(samples[name,case,m]) for m in modes])
        if name in ("order", "line", "remote", "packets"):
            print("case mode publish/1k peak drained refill_ns/op combined_ns/op batch_p99_ns")
            for case in cases:
                for mode in modes:
                    d = counts[name,case,mode]
                    c = d["counters"]
                    trials = samples[name,case,mode]
                    print(case, mode, round(1000*c["published"]/d["operations"], 2),
                          c["peak"], c["drained"],
                          *(round(estimate(trials,k)[0],2) if k in trials[0] else "-"
                            for k in ("refill_ns","combined_ns")),
                          median(t["p99_batch_ns"] for t in trials) if "p99_batch_ns" in trials[0] else "-")
        if name in ("roles", "huge"):
            print("case mode capacity_B cached_B pinned_segments reserved_MiB RSS_delta_MiB footprint_delta_MiB")
            for case in cases:
                for mode in modes:
                    d = counts[name,case,mode]["points"]["idle"]
                    pts = [t["points"] for t in samples[name,case,mode]]
                    print(case, mode, *(d.get(k, "-") for k in ("capacity","cached","cache_segments")),
                          median(p["idle"]["reserved"] for p in pts) / 2**20,
                          *(round(median(p["idle"][k]-p["baseline"][k] for p in pts)/2**20, 2)
                            if pts[0]["idle"][k] else "-" for k in ("rss","footprint")))
        if name == "layout":
            print("case layout requests requested_B stride_B page_requests copies copied_B queries")
            for case in ("mixed", "boundary", "near4k", "resize", "sqlite"):
                for mode in modes:
                    sizes = counts[name,case,mode]["sizes"]
                    def volume(field):
                        return sum((v["allocs"] + v["resizes"]) * v.get(field,1) for v in sizes)
                    print(case,mode,*(volume(k) for k in ("requests","n","stride","pages")),
                          *(sum(v[k] for v in sizes) for k in ("moves","copied","queries")))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("output", type=Path)
    ap.add_argument("--groups", nargs="+", choices=GROUPS, default=list(GROUPS))
    ap.add_argument("--rounds", type=int, default=12)
    ap.add_argument("--scale", type=int, default=4)
    ap.add_argument("--cpu", default="")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--verify-source", action="store_true")
    args = ap.parse_args()
    if not (1 <= args.scale <= 16 and args.rounds >= 1):
        ap.error("expected scale in 1..16 and positive rounds")
    if len(set(args.groups)) != len(args.groups):
        ap.error("duplicate groups")
    if not args.report_only:
        execute(args)
    report(args.output, args.verify_source)
