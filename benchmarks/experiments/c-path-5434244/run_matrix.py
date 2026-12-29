import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

from variants import MODES

if not __debug__:
    raise RuntimeError("These experiments require Python assertions enabled")


def schedule(win):
    cases = ["16", "64", "112", "113", "256", "0", "batch64"]
    if not win:
        cases += [
            "c-hot",
            "c-mixed",
            "c-resize",
            "sqlite",
            "hot1",
            "mixed4",
            "latency4",
            "small-random4",
        ]
    rng = random.Random(5434244)
    for r in range(10):
        if r % 5 == 0:
            orders = {c: rng.sample(MODES, 5) for c in cases}
        for c in rng.sample(cases, len(cases)):
            for i in range(5):
                yield [r + 1, c, i + 1, orders[c][(i + r) % 5]]


def cmd(c, m, win):
    d = Path("bin") / m
    if c.isdigit():
        return [d / ("client.exe" if win else "client"), c]
    if c == "batch64":
        return [d / ("burst.exe" if win else "burst"), "64"]
    if c.startswith("c-") or c == "sqlite":
        return [d / "c-api", "bo", c, "4"]
    return [d / "bomalloc-compare", "bo", c[:-1], c[-1], "4"]


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def hashes():
    return {p.as_posix(): sha(p) for p in Path("bin").rglob("*") if p.is_file()}


def run(name, study="samples", plan=schedule, command=cmd, modes=MODES):
    out = Path(name)
    out.mkdir(exist_ok=True)
    raw = out / (study + ".jsonl")
    win = os.name == "nt"
    meta = dict(
        platform=platform.platform(),
        arch=platform.machine(),
        cpus=os.cpu_count(),
        compiler=Path("bin/compiler.txt").read_text(),
        start=time.time(),
        hashes=hashes(),
    )
    for m in modes:
        d = Path("bin") / m
        for f in ["abi.exe", "sweep.exe"] if win else ["abi", "sweep", "static-abi"]:
            subprocess.run([d / f], check=True)
        lib = next(d.glob("*bomalloc_ffi.*"))
        subprocess.run([sys.executable, "checks/dynamic.py", lib], check=True)
    checks = {}
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("MIMALLOC_", "MALLOC_", "Malloc", "LD_PRELOAD", "DYLD_", "JEMALLOC_", "_RJEM_")
        )
    }
    with raw.open("x", newline="\n") as f:
        last_round = 0
        for k in plan(win):
            r, c, _, m = k
            if last_round != r:
                last_round = r
                print(name, r, flush=True)
            data = subprocess.check_output(command(c, m, win), text=True, env=env, timeout=90)
            if c == "batch64":
                t, s = map(int, data.split())
                row = dict(operations=2097152, elapsed_ns=t, checksum=s)
                assert s == 46 * 2097152
            else:
                row = json.loads(data)
            proof = row["operations"], row.get("checksum")
            assert (
                checks.setdefault(c, proof) == proof
                and row["elapsed_ns"] > 0
                and row["operations"] > 0
            )
            if c == "latency4":
                assert 0 <= row["p50_ns"] <= row["p95_ns"] <= row["p99_ns"] <= row["p999_ns"]
            print(json.dumps(dict(key=k, **row), separators=(",", ":")), file=f, flush=True)
    assert meta["hashes"] == hashes()
    meta.update(end=time.time(), sha256=sha(raw))
    (out / ("meta.json" if study == "samples" else study + ".json")).write_text(
        json.dumps(meta, indent=2) + "\n"
    )


if __name__ == "__main__":
    run(sys.argv[1])
