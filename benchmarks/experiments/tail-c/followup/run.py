"""Run separately on each host: python run.py bin samples.csv [smoke|first|second|full]."""
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import time

CACHE = ("base", "lend", "cap", "tiny")
C = ("base", "once")
MAIN = [
    ("latency", 4, 4, CACHE), ("steady", 4, 4, CACHE),
    ("mixed", 4, 4, CACHE), ("remote", 4, 2, CACHE),
    ("client64", 1, 1, C), ("client0", 1, 1, C),
    ("burst64", 1, 1, C), ("burst8192", 1, 1, C), ("burst131072", 1, 1, C),
    ("c-hot", 1, 2, C), ("c-resize", 1, 2, C), ("c-mixed", 1, 4, C),
    ("sqlite", 1, 2, C),
]
GUARDS = [
    ("latency", 1, 4, CACHE), ("medium-random", 4, 1, CACHE),
    ("shuffled", 4, 1, CACHE), ("resize-256", 1, 2, CACHE),
    ("small-random", 1, 4, CACHE), ("medium", 4, 2, CACHE),
    ("c-mixed", 1, 4, CACHE), ("sqlite", 1, 2, CACHE),
]
FIELDS = ("group batch round position case threads scale variant phase skip warm "
          "operations elapsed_ns checksum samples p50_ns p95_ns p99_ns p999_ns t500 t1000 "
          "before idle trimmed reserved").split()


def schedule(mode):
    for batch in (1, 2):
        if (batch == 1 and mode == "second") or (batch == 2 and mode in ("first", "smoke")):
            continue
        rng = random.Random(412799 + batch)
        groups = [("main", 16, MAIN), ("guard", 8, GUARDS), ("memory", 4, [("dense", 16, 1, CACHE)])]
        orders = {}
        for r in range(16 if mode != "smoke" else 1):
            runs = [(group, item) for group, count, items in groups if r < count for item in items]
            rng.shuffle(runs)
            for group, (case, n, scale, variants) in runs:
                m = len(variants)
                if r % m == 0:
                    orders[group, case, n] = rng.sample(variants, m)
                order = orders[group, case, n]
                phase = (13 * (16 * (batch-1) + r)) % 32 if case in ("latency", "steady") else 0
                skip = (batch-1) * 4 if case in ("mixed", "latency", "steady", "small-random") else 0
                for i in range(m):
                    yield dict(group=group, batch=batch, round=r+1, position=i+1, case=case,
                               threads=n, scale=scale, variant=order[(i+r) % m],
                               phase=phase, skip=skip, warm=16384 if case == "steady" else 0)


def execute(root, row):
    case, n, scale = row["case"], row["threads"], row["scale"]
    d = root/row["variant"]
    env = dict(os.environ, BO_PHASE=str(row["phase"]), BO_WARM=str(row["warm"]), BO_SKIP=str(row["skip"]))
    if case.startswith(("client", "burst")):
        prog = "client" if case.startswith("client") else "burst"
        args = [case[len(prog):]]
    elif case.startswith("c-") or case == "sqlite":
        prog, args = "c-api", ["bo", case, str(scale)]
    elif case == "dense":
        prog, args = "retention", [case]
    else:
        prog, args = "bomalloc-compare", ["bo", "latency" if case == "steady" else case, str(n), str(scale)]
    exe = d / (prog + (".exe" if os.name == "nt" else ""))
    raw = subprocess.check_output([str(exe), *args], cwd=d, env=env, timeout=90, text=True)
    if prog == "burst":
        elapsed, checksum = map(int, raw.split())
        count = 2097152 if case == "burst64" else 262144
        assert checksum == 46 * count
        result = dict(operations=count, elapsed_ns=elapsed, checksum=checksum)
    else:
        result = json.loads(raw)
    if case == "dense":
        for key in ("idle", "trimmed", "before"):
            result[key] = result[key][0]
    else:
        assert result["operations"] > 0 and result["elapsed_ns"] > 0
    if case in ("latency", "steady"):
        assert result["samples"] == (131072 * scale - row["warm"]) // 32 * n
        assert 0 <= result["t1000"] <= result["t500"] <= result["samples"]
    return result


def main(root, output, mode):
    assert mode in ("smoke", "first", "second", "full")
    start = time.monotonic()
    hashed = {str(p.relative_to(root)).replace(chr(92), "/"): hashlib.sha256(p.read_bytes()).hexdigest()
              for d in (*CACHE, "once") for p in sorted((root/d).iterdir()) if p.is_file()
              and p.suffix in ("", ".dll", ".exe", ".so", ".dylib")}
    output.with_suffix(".hashes.json").write_text(json.dumps(hashed, indent=2)+"\n")
    with output.open("x", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for index, row in enumerate(schedule(mode), 1):
            writer.writerow({**row, **execute(root, row)})
            out.flush()
            if index % 100 == 0:
                print(index, round(time.monotonic()-start, 1), flush=True)
    print("done", index, round(time.monotonic()-start, 1), flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3] if len(sys.argv)>3 else "full")
