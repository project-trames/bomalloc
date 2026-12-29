"""Time independent processes. Each mode occupies every position equally."""

import hashlib
import json
import os
import platform
import random
import subprocess
import sys
import time
from pathlib import Path

from build import EXT, verify
from variant import DIAG, PUBLIC

if not __debug__:
    raise RuntimeError("Enable Python assertions")

COMMON = ["hot", "mix16", "mix128", "mix", "moved", "bare", "replay", "batch", "handoff"]
EXTRA = ["pages", "query", "resize", "direct", "huge"]


def plan():
    rng = random.Random(292901)
    groups = {("abi", c): PUBLIC for c in COMMON + EXTRA}
    groups.update({("diag", c): DIAG for c in COMMON})
    orders = {}
    for r in range(12):
        for key, names in groups.items():
            if r % len(names) == 0:
                orders[key] = rng.sample(names, len(names))
        for key in rng.sample(list(groups), len(groups)):
            n = len(groups[key])
            for j in range(n):
                yield [r + 1, *key, j + 1, orders[key][(j + r) % n]]


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def binaries():
    return {p.as_posix(): sha(p) for p in Path("bin").rglob("*") if p.is_file()}


def main(host, study="samples", modes=PUBLIC, order=plan):
    out = Path(host)
    out.mkdir(exist_ok=True)
    raw = out / (study + ".jsonl")
    meta = dict(
        os=platform.platform(),
        arch=platform.machine(),
        cpus=os.cpu_count(),
        rustc=Path("bin/compiler.txt").read_text(),
        binaries=binaries(),
    )
    for m in modes:
        verify(m)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_PRELOAD", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    with raw.open("x", newline="\n") as f:
        meta["start"] = time.time()
        last = 0
        for key in order():
            r, group, case, _, mode = key
            if last != r:
                last = r
                print(host, r, flush=True)
            d = Path("bin") / (mode if group == "abi" else "diag")
            s = subprocess.check_output([d / ("traffic" + EXT), mode, case], env=env, timeout=90)
            ops, ns, check, reserved = map(int, s.split())
            assert check == 17 * ops and ns > 0 and ops > 0
            data = dict(key=key, operations=ops, elapsed_ns=ns, checksum=check, reserved=reserved)
            print(json.dumps(data, separators=(",", ":")), file=f, flush=True)
    assert meta["binaries"] == binaries()
    meta.update(end=time.time(), sha256=sha(raw))
    (out / ("meta.json" if study == "samples" else study + ".json")).write_bytes(
        (json.dumps(meta, indent=2) + "\n").encode()
    )


if __name__ == "__main__":
    main(sys.argv[1])
