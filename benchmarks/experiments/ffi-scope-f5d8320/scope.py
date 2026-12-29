"""Run both APIs in one Rust process as well as the original external clients."""

import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

if not Path(__file__).with_name("bench.py").exists():
    for name in ("lanes-220f712", "growth-91f69b0"):
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / name))

from bench import DENSE, cases as previous, measure, sha  # noqa: E402

MODES = ["base", "own", "direct", "pages"]
DUAL = ["rust-only", "alternate", "ffi-only", "shim"]


def cases(suite):
    return previous(suite) + DUAL


def order(suite, modes=MODES, plans_for=cases):
    rng = random.Random(291229)
    tests = plans_for(suite)
    for r in range(12):
        if r % 4 == 0:
            plans = {c: rng.sample(modes, 4) for c in tests}
        for c in rng.sample(tests, len(tests)):
            for i in range(4):
                yield [r + 1, c, i + 1, plans[c][(r + i) % 4]]


def run_one(c, m, env):
    from build import EXT

    if c not in DENSE + DUAL:
        return measure(c, m, env)
    d = Path("bin") / m
    if c in DUAL:
        cmd = [d / ("dual" + EXT), c]
    else:
        cmd = [d / ("dense" + EXT), m, c]
    n, t, v, *rest = map(int, subprocess.check_output(cmd, timeout=120, env=env).split())
    row = dict(operations=n, elapsed_ns=t, checksum=v)
    if c in DUAL:
        rust, ffi = rest
        row.update(rust=rust, ffi=ffi, reserved=rust if m == "base" else rust + ffi)
    else:
        res, req, first, end, total = rest
        row.update(reserved=res, requested=req, first=first, last=end, capacity_sum=total)
    return row


def collect(name, modes=MODES, plans_for=cases):
    from build import EXT, run, verify
    from run import binaries

    host = Path(name)
    host.mkdir(exist_ok=True)
    data = host / "samples.jsonl"
    suite = Path("bin/base/c-api").is_file()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_PRELOAD", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    checks = {}
    for m in modes:
        verify(m)
        d = Path("bin") / m
        run(d / ("paths" + EXT))
        check = subprocess.check_output([d / ("dual" + EXT), "check", m], env=env)
        checks[m] = dict(
            heaps=list(map(int, check.split())), rust_rlib=json.loads((d / "rust.json").read_text())
        )
    meta = dict(
        os=platform.platform(),
        arch=platform.machine(),
        cpus=os.cpu_count(),
        rustc=Path("bin/compiler.txt").read_text(),
        suite=suite,
        binaries=binaries(),
        checks=checks,
        start=time.time(),
    )
    last = 0
    with data.open("x", newline="\n") as f:
        for key in order(suite, modes, plans_for):
            r, c, _, m = key
            if r != last:
                print(name, r, flush=True)
                last = r
            row = run_one(c, m, env)
            print(json.dumps(dict(key=key, **row), separators=(",", ":")), file=f, flush=True)
    assert meta["binaries"] == binaries()
    meta.update(end=time.time(), sha256=sha(data))
    (host / "meta.json").write_bytes((json.dumps(meta, indent=2) + "\n").encode())


if __name__ == "__main__":
    collect(sys.argv[1])
