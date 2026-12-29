"""Repeat the ARM64 C callback case with 16x the operations per process."""

import json
import os
import random
import sys
import subprocess
from pathlib import Path
from scope import sha
from follow import SECOND


def schedule():
    rng = random.Random(290012)
    for r in range(12):
        if r % 4 == 0:
            plan = rng.sample(SECOND, 4)
        for i in range(4):
            yield [r + 1, "c-mixed", i + 1, plan[(r + i) % 4]]


def collect(host):
    base = Path(host)
    prev = json.loads((Path("extra") / host / "meta.json").read_text())["binaries"]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_PRELOAD", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }

    def check():
        for m in SECOND:
            p = Path("bin") / m / "c-api"
            assert prev[p.as_posix()] == sha(p)

    check()
    data = base / "extended.jsonl"
    with data.open("x", newline="\n") as out:
        for key in schedule():
            m = key[-1]
            row = json.loads(
                subprocess.check_output(
                    [Path("bin") / m / "c-api", "bo", "c-mixed", "32"], env=env, timeout=60
                )
            )
            print(json.dumps(dict(key=key, **row), separators=(",", ":")), file=out, flush=True)
    check()
    (base / "extended.sha256").write_bytes((sha(data) + "\n").encode())


if __name__ == "__main__":
    collect(sys.argv[1])
