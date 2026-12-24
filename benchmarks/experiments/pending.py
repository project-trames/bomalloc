#!/usr/bin/env python3
"""Run unpublished alternative Pending implementations in temporary copies."""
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
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
import lab
import run

# Compare like budgets first. The last variant changes only the object cap.
CONFIG = {"one": (1, 16, False), "two-lru": (2, 16, False), "four-lru": (4, 16, False),
          "two-largest": (2, 16, True), "four-largest": (4, 16, True), "four-wide": (4, 64, False)}
MODES = {"order": "batched", "packets": "default", "remote": "default"}
PLAN = {g: (list(CONFIG), lab.GROUPS[g][1]) for g in MODES}
TEMPLATE = HERE / "pending.rs.in"


def variants(work):
    for path in ("Cargo.toml", "Cargo.lock"):
        shutil.copy2(ROOT / path, work)
    for component in ("crates/bomalloc-core", "crates/bomalloc", "crates/bomalloc-ffi", "benchmarks"):
        source, dest = ROOT / component, work / component
        shutil.copytree(source / "src", dest / "src")
        shutil.copy2(source / "Cargo.toml", dest)
    benches = Path("crates/bomalloc-core/benches")
    shutil.copytree(ROOT / benches, work / benches)
    shutil.copy2(ROOT / "benchmarks/Cargo.lock", work / "benchmarks")
    segment = work / "crates/bomalloc-core/src/segment.rs"
    original = segment.read_text()
    first = original.index("// A batch holds one mask")
    end = original.index("impl Drop for Pending", first)
    for name, (slots, limit, largest) in CONFIG.items():
        if slots > 1:
            constants = (f"const SLOTS:usize={slots};\nconst LIMIT:u8={limit};\n"
                         f"const LARGEST:bool={str(largest).lower()};\n")
            segment.write_text(original[:first] + constants + TEMPLATE.read_text() + original[end:])
        lab.build(work / name, work / "benchmarks")
        yield name, dict(segment=lab.hash_file(segment),
                         **{k:lab.hash_file(run.executable(work / name,k)) for k in ("lab","counts")})


def digest():
    paths = (Path(__file__), TEMPLATE, Path(lab.__file__), Path(run.__file__))
    return hashlib.sha256("".join(lab.hash_file(p) for p in paths).encode()).hexdigest()


def execute(out, rounds, scale):
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "samples.jsonl"
    if raw.exists():
        raise FileExistsError("use a fresh directory")
    meta = dict(schema=1, revision=run.digest(), scripts=digest(), config=CONFIG,
                host=platform.system(), arch=platform.machine(), rounds=rounds, scale=scale,
                cpu=run.cpu_model(), cpus=os.cpu_count(), os_release=platform.release(),
                page_bytes=mmap.PAGESIZE, rustflags=os.getenv("RUSTFLAGS", ""),
                seed=lab.SEED, compiler=subprocess.check_output(["rustc","-V"], text=True).strip(),
                started_utc=datetime.now(timezone.utc).isoformat())
    # The original crate is never rewritten. Stage beside it to inherit an
    # optional local Cargo vendor configuration. Keep the same path and
    # profile for every variant, including the unmodified control.
    with TemporaryDirectory(dir=ROOT) as tmp:
        work = Path(tmp)
        meta["variants"] = dict(variants(work))
        for kind in ("lab", "counts"):
            if len({v[kind] for v in meta["variants"].values()}) != len(CONFIG):
                raise ValueError("variant executables were not distinct")
        meta["cold"] = {v:lab.launch(run.executable(work/v,"counts"), "pins", "cold", "all", 1)
                        for v in CONFIG}
        with raw.open("x") as f:
            for feature, n in [("counts",1), ("lab",rounds)]:
                for r,g,c,i,v in lab.schedule(PLAN,n,lab.SEED):
                    row = lab.launch(run.executable(work/v,feature),g,MODES[g],c,scale)
                    if row["counts"] != (feature == "counts"):
                        raise ValueError("wrong executable")
                    row.update(group=g, case=c, variant=v, round=r, order=i)
                    print(json.dumps(row,separators=(",",":")), file=f, flush=True)
    if meta["revision"] != run.digest() or meta["scripts"] != digest():
        raise ValueError("source changed during comparison")
    meta["raw_sha256"] = lab.hash_file(raw)
    meta["ended_utc"] = datetime.now(timezone.utc).isoformat()
    (out / "environment.json").write_text(json.dumps(meta,indent=2)+"\n")


def read(out, verify=False):
    meta = json.loads((out/"environment.json").read_text())
    raw = out / "samples.jsonl"
    if meta["schema"] != 1 or meta["rounds"] < 1 or not 1 <= meta["scale"] <= 16:
        raise ValueError("invalid metadata")
    for name, (_, limit, _) in CONFIG.items():
        snapshot = meta["cold"][name]
        c = snapshot["counters"]
        if (snapshot["objects"] != 3841 or c["pending"] != 3841 or not 0 < c["peak"] <= limit
                or c["released"] != (0 if snapshot["cold_pinned"] else 2 * 1024 * 1024)):
            raise ValueError("inconsistent cold target")
    for kind in ("segment", "lab", "counts"):
        if len({meta["variants"][v][kind] for v in CONFIG}) != len(CONFIG):
            raise ValueError("duplicate variant")
    if meta["raw_sha256"] != lab.hash_file(raw) or meta["config"] != {k:list(v) for k,v in CONFIG.items()}:
        raise ValueError("changed measurements or variant definitions")
    if verify and (meta["revision"] != run.digest() or meta["scripts"] != digest()):
        raise ValueError("source mismatch")
    data = iter(map(json.loads,raw.read_text().splitlines()))
    obs, trials, signatures = {}, defaultdict(list), {}
    for counts,n in [(True,1),(False,meta["rounds"])]:
        for r,g,c,i,v in lab.schedule(PLAN,n,meta["seed"]):
            row = next(data, {})
            key=(g,c,v)
            if tuple(row.get(k) for k in ("round","group","case","order","variant","counts")) != (r,g,c,i,v,counts):
                raise ValueError("incorrect schedule")
            signature=(row["operations"],row["checksum"])
            if signature[0] <= 0 or signatures.setdefault((g,c),signature)!=signature:
                raise ValueError("different workloads")
            if counts:
                d=row["counters"]
                if ("elapsed_ns" in row or d["pending"]!=signature[0]
                        or not 0<d["published"]<=d["pending"] or not 0<d["peak"]<=CONFIG[v][1]
                        or (g=="order" and (d["drained"]!=signature[0] or d["released"]!=0))):
                    raise ValueError("invalid counter snapshot")
                obs[key]=row
            else:
                if "counters" in row or row["elapsed_ns"]<=0:
                    raise ValueError("instrumented or empty trial")
                if g!="packets" and row["combined_ns"]!=row["elapsed_ns"]+row["refill_ns"]:
                    raise ValueError("reissue missing")
                if g!="remote" and row["p99_batch_ns"]<=0:
                    raise ValueError("missing tail")
                trials[key].append(row)
    if next(data,None) is not None:
        raise ValueError("extra trial")
    return meta,obs,trials


def report(out, verify=False):
    meta,obs,trials=read(out,verify)
    print("cold segment still pinned",*[v for v in CONFIG if meta["cold"][v]["cold_pinned"]])
    print("group case variant masks/1k peak ns/op rMAD% faster_rounds combined_ns/op p99_batch_ns")
    for g,(_,cases) in PLAN.items():
        for c in cases:
            for v in CONFIG:
                d = obs[g,c,v]["counters"]
                t = trials[g,c,v]
                wins = sum(a["elapsed_ns"]<b["elapsed_ns"] for a,b in zip(t,trials[g,c,"one"]))
                print(g,c,v,round(1000*d["published"]/d["pending"],1),d["peak"],
                      *(round(x,2) for x in lab.estimate(t)),wins,
                      round(lab.estimate(t,"combined_ns")[0],2) if g!="packets" else "-",
                      median(r["p99_batch_ns"] for r in t) if g!="remote" else "-")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--rounds", type=int, default=12)
    cli.add_argument("--scale", type=int, default=4)
    cli.add_argument("--verify-source", action="store_true")
    cli.add_argument("--report-only", action="store_true")
    args=cli.parse_args()
    if not args.report_only:
        if args.rounds<1 or not 1<=args.scale<=16:
            cli.error("need positive rounds and scale from 1 to 16")
        execute(args.output,args.rounds,args.scale)
    report(args.output,args.verify_source)
