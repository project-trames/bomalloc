#!/usr/bin/env python3
"""Build, run and audit isolated comparisons. Requires Python 3.9+."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import mmap
import os
from pathlib import Path
import platform
import random
import statistics as stats
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
NAMES = ["bo", "mi", "je", "sys"]
EXTENDED = ["bo", "mi", "je", "sn", "rp", "sys"]
PEERS = {
    "snmalloc-0.7.6": ("microsoft/snmalloc", "41eb07b22c835051e7f28e812b2436c56f7476fe1dde4aeafb5a5c1ebcec1547"),
    "rpmalloc-2.0.1": ("mjansson/rpmalloc", "7e91cac119f34a4c49f74c9c6eef305601871f470f65c76dd31f0c5c49db7360"),
}
MICRO = {
    "tiny": [1], "hot": [1, 4], "page": [1], "bulk": [1, 4],
    "small-random": [1, 4], "boundaries": [1],
    "mixed": [1, 2, 4, 8], "latency": [1, 4], "medium": [1, 4],
    "aligned": [1], "zero": [1], "resize": [1], "large": [1],
    "large-random": [1, 4], "medium-random": [1, 4], "huge": [1],
}
TRAFFIC = {
    "remote": [1, 4], "striped": [4], "shuffled": [1, 4],
    "handoff": [2], "fanout": [5], "fanin": [5], "ring": [4], "churn": [1],
}
APPS = {"json": [1, 4], "index": [1, 4], "tree": [1, 4], "messages": [2, 5]}
C_ABI = {"c-hot": [1], "c-mixed": [1], "c-resize": [1], "sqlite": [1]}
MEMORY = {"burst": [1], "pinned": [1], "fragmented": [1], "large-live": [1],
          "idle-workers": [64], "idle-mixed": [16], "large-wave": [4]}
SUITES = {"Rust allocation workloads": MICRO,
          "Ownership transfer and thread lifetime": TRAFFIC,
          "Rust applications using the global allocator": APPS,
          "C allocation APIs and SQLite": C_ABI}
CASES = [(name, n) for suite in [*SUITES.values(), MEMORY]
         for name, threads in suite.items() for n in threads]
# Keep the published balanced matrix stable. Select these with --cases.
RESIZE_CASES = [(name, 1) for name in ("resize-8", "resize-64", "resize-256", "regrow")]
MICRO.update({name: [n] for name, n in RESIZE_CASES})
POINTS = ["before", "full", "freed", "idle", "trimmed", "final"]
KEYS = ["case", "threads", "round", "order", "allocator", "operations",
        "elapsed_ns", "checksum", "p50_ns", "p95_ns", "p99_ns", "p999_ns",
        "requested", "kept", *POINTS, *["fp_" + k for k in POINTS]]


def digest(root=ROOT):
    h = hashlib.sha256()
    files = [root.parent / "Cargo.toml", root / "Cargo.lock", root / "build.rs", root / "src/sn.cc"]
    for base in [root.parent / "crates" / c for c in ("bomalloc-core", "bomalloc", "bomalloc-ffi")] + [root]:
        files += [base / "Cargo.toml", *sorted((base / "src").rglob("*.rs"))]
    for path in files:
        h.update(path.relative_to(root.parent).as_posix().encode() + b"\0")
        h.update(path.read_bytes() + b"\0")
    return h.hexdigest()


def executable(directory, name):
    return directory / (name + ".exe" if os.name == "nt" else name)


def binary_hashes(directory, allocators=NAMES):
    names = ["bomalloc-compare", "c-api"] + ["app-" + a for a in allocators]
    return {n: hashlib.sha256(executable(directory, n).read_bytes()).hexdigest() for n in names}


def schedule(selected, rounds, seed, names=NAMES):
    # Rotate each randomized permutation so every allocator occupies every
    # position once per complete rotation. Shuffle the case order every round.
    rng = random.Random(seed)
    for r in range(rounds):
        if r % len(names) == 0:
            orders = {pair: rng.sample(names, len(names)) for pair in selected}
        offset = r % len(names)
        for pair in rng.sample(selected, len(selected)):
            order = orders[pair]
            for i, allocator in enumerate(order[offset:] + order[:offset]):
                yield r + 1, pair, i + 1, allocator


def command(directory, allocator, case, n, scale):
    if case in APPS:
        return [executable(directory, "app-" + allocator), case, str(n), str(scale)]
    if case in C_ABI:
        return [executable(directory, "c-api"), allocator, case, str(scale)]
    return [executable(directory, "bomalloc-compare"), allocator, case, str(n), str(scale)]


def cpu_model():
    if platform.system() == "Linux":
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, name = line.partition(":")
            if key.strip() in ("model name", "Hardware") and name.strip():
                return name.strip()
    return platform.processor() or platform.machine()


def prepare_peers(cache, dest):
    # Only extract the two byte-for-byte pinned archives into a fresh tree.
    cache.mkdir(parents=True, exist_ok=True)
    for name, (repo, expected) in PEERS.items():
        archive = cache / (name + ".tar.gz")
        if not archive.exists():
            url = f"https://codeload.github.com/{repo}/tar.gz/refs/tags/{name.split('-')[-1]}"
            tmp = dest / archive.name
            subprocess.run(["curl", "-fsSL", "--retry", "2", url, "-o", tmp], check=True)
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != expected:
                raise ValueError(f"unexpected download for {name}")
            tmp.replace(archive)
        if hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
            raise ValueError(f"archive checksum mismatch: {archive}")
        subprocess.run(["tar", "-xzf", archive, "-C", dest], check=True)


def run(args):
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    if (out / "raw.csv").exists():
        raise FileExistsError("use a fresh directory or --report-only")
    target = Path(os.environ.get("BOMALLOC_BENCH_TARGET", ROOT / "target")).resolve()
    directory = target / "release"
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MIMALLOC_", "MALLOC_", "_RJEM_", "JEMALLOC_", "DYLD_", "LD_PRELOAD", "Malloc"))}
    names = EXTENDED if args.extended else NAMES
    selected = CASES
    if args.cases:
        selected = [(c, n) for c, n in CASES + RESIZE_CASES if c in args.cases]
        if set(args.cases) - {c for c, _ in selected}:
            raise ValueError("unknown case")
    if args.rounds < 1 or args.scale < 1:
        raise ValueError("rounds and scale must be positive")
    source_hash = digest()
    cmd = ["cargo", "build", "--bins", "--release", "--locked", "-j", "3", "--target-dir", target]
    if args.extended:
        target.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target) as native:
            prepare_peers(target / "archives", Path(native))
            subprocess.run(cmd + ["--features", "extended"], cwd=ROOT, check=True,
                           env=dict(os.environ, BOMALLOC_PEERS=native))
    else:
        subprocess.run(cmd, cwd=ROOT, check=True)
    metadata = {
        "schema": 2, "label": args.label, "os": platform.system(), "arch": platform.machine(),
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "cpu": args.cpu or cpu_model(), "libc": platform.libc_ver(),
        "python": platform.python_version(), "rustflags": os.getenv("RUSTFLAGS", ""),
        "os_release": platform.release(), "cpus": os.cpu_count(), "page_bytes": mmap.PAGESIZE,
        "rustc": subprocess.check_output(["rustc", "-V"], text=True, cwd=ROOT).strip(),
        "cc": subprocess.check_output([os.getenv("CC", "cc"), "--version"], text=True).splitlines()[0],
        "sqlite": subprocess.check_output([executable(directory, "c-api"), "--sqlite-version"], text=True).strip(),
        "scale": args.scale, "rounds": args.rounds, "seed": args.seed, "cases": selected,
        "source_sha256": source_hash, "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "binary_sha256": binary_hashes(directory, names),
    }
    if args.extended:
        metadata.update(allocators=names, archives={k: v[1] for k, v in PEERS.items()},
                        cxx=subprocess.check_output([os.getenv("CXX", "c++"), "--version"],
                                                    text=True).splitlines()[0])
    with (out / "raw.csv").open("x", newline="") as raw:
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        writer = csv.DictWriter(raw, KEYS, lineterminator="\n")
        writer.writeheader()
        for k, (r, (case, n), i, allocator) in enumerate(schedule(selected, args.rounds, args.seed, names), 1):
            cmd = command(directory, allocator, case, n, args.scale)
            result = subprocess.check_output(cmd, text=True, env=env, timeout=120)
            row = json.loads(result)
            writer.writerow(dict(row, case=case, threads=n, round=r, order=i, allocator=allocator))
            raw.flush()
            if k % (len(selected) * len(names)) == 0:
                print(f"{out.name} completed round {r}/{args.rounds}", flush=True)
    if digest() != source_hash or binary_hashes(directory, names) != metadata["binary_sha256"]:
        raise RuntimeError("allocator, workload source or binaries changed during run")
    metadata["raw_sha256"] = hashlib.sha256((out / "raw.csv").read_bytes()).hexdigest()
    (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")


def measurements(out, meta):
    names = meta.get("allocators", NAMES)
    if names not in (NAMES, EXTENDED):
        raise ValueError("unknown allocator list")
    if names == EXTENDED and meta.get("archives") != {k: v[1] for k, v in PEERS.items()}:
        raise ValueError("missing or unexpected extended sources")
    return read_samples(out, meta, names)


def read_samples(out, meta, names):
    """Validate a scheduled comparison, including paired builds of one allocator."""
    if "raw_sha256" in meta and hashlib.sha256((out / "raw.csv").read_bytes()).hexdigest() != meta["raw_sha256"]:
        raise ValueError("raw data hash mismatch")
    groups = {}
    observed = []
    with (out / "raw.csv").open() as raw:
        for row in csv.DictReader(raw):
            pair = row["case"], int(row["threads"])
            key = (*pair, row["allocator"])
            observed.append((int(row["round"]), pair, int(row["order"]), key[-1]))
            groups.setdefault(key, []).append({k: int(v) for k, v in row.items()
                                               if v and k not in ("case", "allocator")})
    expected = [tuple(x) for x in meta["cases"]]
    if not expected or len(set(expected)) != len(expected) or meta["rounds"] < 1:
        raise ValueError("missing or duplicate cases or invalid round count")
    if meta.get("schema") == 2 and any(x not in CASES + RESIZE_CASES for x in expected):
        raise ValueError("unknown benchmark configuration")
    if meta.get("schema") == 2 and observed != list(schedule(expected, meta["rounds"], meta["seed"], names)):
        raise ValueError("incomplete run or unexpected allocator order")
    if len(observed) != len(expected) * len(names) * meta["rounds"]:
        raise ValueError("unexpected sample count")
    for case, n in expected:
        cells = [groups[case, n, a] for a in names]
        for rows in cells:
            if sorted(r["round"] for r in rows) != list(range(1, meta["rounds"] + 1)):
                raise ValueError(f"incomplete cell for {case}/{n}")
        rows = [r for cell in cells for r in cell]
        if case in MEMORY:
            if len({(r.get("requested"), r.get("kept")) for r in rows}) != 1:
                raise ValueError(f"inconsistent live payload in {case}")
            for r in rows:
                if any(r.get(key, 0) <= 0 for key in POINTS):
                    raise ValueError("missing RSS measurement")
                if meta.get("schema") == 2:
                    if not 0 <= r.get("kept", -1) < r.get("requested", 0):
                        raise ValueError("invalid live payload")
                    if meta.get("os") == "Darwin" and any(r.get("fp_" + key, 0) <= 0 for key in POINTS):
                        raise ValueError("missing physical footprint")
            continue
        if len({r["operations"] for r in rows}) != 1 or any(
                r["operations"] <= 0 or r["elapsed_ns"] <= 0 for r in rows):
            raise ValueError(f"inconsistent work in {case}/{n}")
        if case in APPS or case in C_ABI:
            if len({r["checksum"] for r in rows}) != 1 or not rows[0]["checksum"]:
                raise ValueError(f"checksum mismatch in {case}/{n}")
        if case == "latency":
            for row in rows:
                samples = [row[k] for k in ("p50_ns", "p95_ns", "p99_ns", "p999_ns") if k in row]
                if (not samples or samples[0] < 0 or samples != sorted(samples)
                        or (meta.get("schema") == 2 and len(samples) != 4)):
                    raise ValueError(f"invalid percentiles in {case}/{n}")
    return groups


def report(out):
    meta = json.loads((out / "environment.json").read_text())
    groups = measurements(out, meta)
    names = meta.get("allocators", NAMES)
    title = meta.get("label") or f"{meta['os']} {meta['arch']}"
    processes = "process" if meta["rounds"] == 1 else "processes"
    lines = [f"# {title} allocator comparison", "",
             f"{len(meta['cases'])} cases, {meta['rounds']} fresh {processes} per cell, "
             f"scale {meta['scale']}. See [raw measurements](raw.csv), "
             "[environment](environment.json) and [work definitions](../../README.md).", "",
             "Tables show median elapsed nanoseconds per operation. Lower is better. "
             "Each throughput ratio divides the competitor's time by bomalloc's time. "
             "A ratio above 1 favors bomalloc. MAD shows the relative median absolute "
             "deviation in percent for bomalloc, mimalloc, jemalloc and System in that order."]
    if names == EXTENDED:
        lines[-1] = lines[-1].replace("jemalloc and System", "jemalloc, snmalloc, rpmalloc and System")
        lines += ["", "snmalloc 0.7.6 and rpmalloc 2.0.1 use named entry points. "
                  "The snmalloc trim step only cleans unused allocators. "
                  "rpmalloc_thread_collect is a no-op in this release."]
    for title, suite in SUITES.items():
        subset = [(c, n) for c, n in meta["cases"] if c in suite]
        if not subset:
            continue
        extra = " snmalloc | rpmalloc |" if names == EXTENDED else ""
        ratios = " vs sn | vs rp |" if names == EXTENDED else ""
        lines += ["", "## " + title, "",
                  f"| Case | Threads | bomalloc | mimalloc | jemalloc |{extra} System | vs mi | vs je |{ratios} MAD % |",
                  "| --- |" + " ---: |" * (2 * len(names) - 1) + " --- |"]
        for case, n in subset:
            costs = [[r["elapsed_ns"] / r["operations"] for r in groups[case, n, a]] for a in names]
            medians = [stats.median(cost) for cost in costs]
            bo = medians[0]
            mad = " / ".join(f"{stats.median(abs(x-m) for x in c)*100/m:.1f}"
                             for c, m in zip(costs, medians))
            values = " | ".join(f"{m:.2f}" for m in medians)
            ratios = " | ".join(f"{m/bo:.2f}×" for m in medians[1:-1])
            lines.append(f"| {case} | {n} | {values} | {ratios} | {mad} |")
    latency = [(c, n) for c, n in meta["cases"] if c == "latency"]
    if latency:
        lines += ["", "## Sampled mixed-operation latency in nanoseconds", "",
                  "Median of process percentiles. Timing includes clock overhead.", "",
                  "| Threads | Allocator | p50 | p95 | p99 | p99.9 |",
                  "| ---: | --- | ---: | ---: | ---: | ---: |"]
        for case, n in latency:
            for a in names:
                rows = groups[case, n, a]
                data = [f"{stats.median(r[k] for r in rows):.0f}" if k in rows[0] else "—"
                        for k in ("p50_ns", "p95_ns", "p99_ns", "p999_ns")]
                lines.append(f"| {n} | {a} | " + " | ".join(data) + " |")
    memory = [(c, n) for c, n in meta["cases"] if c in MEMORY]
    for prefix, title in [("", "Resident"), ("fp_", "Darwin physical footprint")]:
        if not memory or not groups[memory[0] + ("bo",)][0].get(prefix + "before"):
            continue
        lines += ["", "## " + title + " growth over process baseline in MiB", "",
                  "Payload is requested bytes at full load and after freeing. "
                  "Idle is sampled at 200 ms, before explicit trim. Final follows "
                  "release of all survivors and another trim.", "",
                  "| Case | Allocator | Payload full / kept | Full | Freed | Idle | Trim | Final |",
                  "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
        for case, n in memory:
            for a in names:
                rows = groups[case, n, a]
                values = [stats.median((r[prefix + k] - r[prefix + "before"]) / 2**20 for r in rows)
                          for k in POINTS[1:]]
                payload = " / ".join(f"{rows[0][k]/2**20:.2f}" for k in ("requested", "kept")
                                     if k in rows[0]) or "—"
                lines.append(f"| {case} | {a} | {payload} | " + " | ".join(f"{v:.2f}" for v in values) + " |")
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=int, default=4)
    parser.add_argument("--rounds", type=int)
    parser.add_argument("--extended", action="store_true", help="include snmalloc and rpmalloc")
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--label", help="machine and environment name for the report")
    parser.add_argument("--cpu", help="processor description when the OS lacks a model label")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    if args.rounds is None:
        args.rounds = 6 if args.extended else 8
    if not args.report_only:
        run(args)
    report(args.output)
