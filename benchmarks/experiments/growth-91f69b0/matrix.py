"""Independent paired processes. Compare build modes within each host and round."""

import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

MODES = ["base", "hint", "mark", "once", "combo", "bound"]

NORMAL = ["hot", "mix", "pages", "batch", "handoff", "query", "resize"]
PRESSURE = ["chain", "climb", "saw", "large-saw", "run", "huge24", "edge16", "edge64", "over64"]
BENCH = ["c-mixed", "c-resize", "sqlite", "hot1", "mixed4", "small-random4", "latency4"]
TRIO = ["base", "hint", "bound"]


PAIR = ["base", "bound", "packed"]


def groups(suite, follow=False):
    if follow:
        return {c: PAIR for c in NORMAL + PRESSURE + (BENCH if suite else [])}
    result = {c: MODES for c in NORMAL + PRESSURE}
    if suite:
        result.update({c: TRIO for c in BENCH})
    return result


def schedule(suite, follow=False):
    tests = groups(suite, follow)
    rng = random.Random(291231)
    orders = {}
    for r in range(12):
        for c, modes in tests.items():
            if r % len(modes) == 0:
                orders[c] = rng.sample(modes, len(modes))
        for c in rng.sample(list(tests), len(tests)):
            n = len(tests[c])
            for i in range(n):
                yield [r + 1, c, i + 1, orders[c][(i + r) % n]]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def measure(c, m, env):
    from build import EXT

    d = Path("bin") / m
    if c in NORMAL:
        cmd = [d / ("traffic" + EXT), m, c]
    elif c in PRESSURE:
        cmd = [d / ("pressure" + EXT), c]
    elif c.startswith("c-") or c == "sqlite":
        cmd = [d / "c-api", "bo", c, "2"]
    else:
        cmd = [d / "bomalloc-compare", "bo", c[:-1], c[-1], "2"]
    out = subprocess.check_output(cmd, env=env, timeout=120, text=True)
    if c in BENCH:
        return json.loads(out)
    n, t, v, res, *rest = map(int, out.split())
    assert v == n * (46 if c in PRESSURE else 17)
    row = dict(operations=n, elapsed_ns=t, checksum=v, reserved=res)
    if c in PRESSURE:
        row.update(same=rest[0], capacity=rest[1])
    return row


def collect(h, follow=False):
    from build import EXT, run, verify
    from run import binaries

    out = Path(h)
    out.mkdir(exist_ok=True)
    data = out / ("packed.jsonl" if follow else "samples.jsonl")
    suite = (Path("bin") / "bound" / "c-api").is_file()
    meta = dict(
        os=platform.platform(),
        arch=platform.machine(),
        cpus=os.cpu_count(),
        rustc=Path("bin/compiler.txt").read_text(),
        suite=suite,
        binaries=binaries(),
    )
    for m in PAIR if follow else MODES:
        verify(m)
        run(Path("bin") / m / ("paths" + EXT))
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_PRELOAD", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    proof = {}
    last = 0
    meta["start"] = time.time()
    with data.open("x", newline="\n") as f:
        for k in schedule(suite, follow):
            r, c, i, m = k
            if last != r:
                print(h, r, flush=True)
                last = r
            row = measure(c, m, env)
            p = row["operations"], row.get("checksum")
            assert p == proof.setdefault(c, p) and p[0] > 0 and row["elapsed_ns"] > 0
            print(json.dumps(dict(key=k, **row), separators=(",", ":")), file=f, flush=True)
    assert meta["binaries"] == binaries()
    meta.update(end=time.time(), sha256=sha(data))
    (out / ("packed.json" if follow else "meta.json")).write_bytes(
        (json.dumps(meta, indent=2) + "\n").encode()
    )


if __name__ == "__main__":
    collect(sys.argv[1], "--packed" in sys.argv)
