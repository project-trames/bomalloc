"""Repeat the four-thread Rust benchmark with two identical controls per build."""

import json
import os
import random
import subprocess
import sys
from pathlib import Path
from scope import sha

VERSIONS = {"base": "base", "base2": "base", "pages": "pages", "pages2": "pages"}


def schedule():
    rng = random.Random(271230)
    for r in range(12):
        if r % 4 == 0:
            plan = rng.sample(list(VERSIONS), 4)
        for i in range(4):
            yield [r + 1, "latency4", i + 1, plan[(i + r) % 4]]


def collect(h):
    folder = Path(h)
    known = json.loads((folder / "meta.json").read_text())["binaries"]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    data = folder / "tail.jsonl"
    for m in set(VERSIONS.values()):
        p = Path("bin") / m / "bomalloc-compare"
        assert sha(p) == known[p.as_posix()]
    with data.open("x", newline="\n") as f:
        for k in schedule():
            binary = Path("bin") / VERSIONS[k[-1]] / "bomalloc-compare"
            r = json.loads(
                subprocess.check_output([binary, "bo", "latency", "4", "16"], env=env, timeout=60)
            )
            print(json.dumps(dict(key=k, **r), separators=(",", ":")), file=f, flush=True)
    (folder / "tail.sha256").write_bytes((sha(data) + "\n").encode())


if __name__ == "__main__":
    collect(sys.argv[1])
