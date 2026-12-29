"""Counterbalanced independent processes, including dense tiny-object batches."""

import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

if not Path(__file__).with_name("matrix.py").is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "growth-91f69b0"))

from matrix import BENCH, NORMAL, PRESSURE, measure, sha  # noqa: E402

MODES = ["base", "bound", "lane", "rare"]
SECOND = ["base", "bound", "host", "size"]
DENSE = ["tiny16", "odd", "uniform"]


def cases(suite):
    return NORMAL + PRESSURE + DENSE + (BENCH if suite else [])


def order(suite, modes):
    rng = random.Random(220712)
    tests = cases(suite)
    for r in range(12):
        if r % 4 == 0:
            orders = {c: rng.sample(modes, 4) for c in tests}
        for c in rng.sample(tests, len(tests)):
            for i in range(4):
                yield [r + 1, c, i + 1, orders[c][(r + i) % 4]]


def collect(name, modes=MODES):
    from build import EXT, run, verify
    from run import binaries

    host = Path(name)
    host.mkdir(exist_ok=True)
    data = host / "samples.jsonl"
    suite = Path("bin/base/c-api").is_file()
    meta = dict(
        os=platform.platform(),
        arch=platform.machine(),
        cpus=os.cpu_count(),
        rustc=Path("bin/compiler.txt").read_text(),
        suite=suite,
        binaries=binaries(),
    )
    for m in modes:
        verify(m)
        run(Path("bin") / m / ("paths" + EXT))
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_PRELOAD", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    meta["start"] = time.time()
    last = 0
    with data.open("x", newline="\n") as f:
        for key in order(suite, modes):
            r, c, i, m = key
            if last != r:
                print(name, r, flush=True)
                last = r
            if c in DENSE:
                output = subprocess.check_output(
                    [Path("bin") / m / ("dense" + EXT), m, c], timeout=120, env=env
                )
                n, t, v, res, req, first, end, total = map(int, output.split())
                assert v == n * 17
                row = dict(
                    operations=n,
                    elapsed_ns=t,
                    checksum=v,
                    reserved=res,
                    requested=req,
                    first=first,
                    last=end,
                    capacity_sum=total,
                )
            else:
                row = measure(c, m, env)
            print(json.dumps(dict(key=key, **row), separators=(",", ":")), file=f, flush=True)
    assert meta["binaries"] == binaries()
    meta.update(end=time.time(), sha256=sha(data))
    (host / "meta.json").write_bytes((json.dumps(meta, indent=2) + "\n").encode())


if __name__ == "__main__":
    collect(sys.argv[1])
