"""WSL follow-up with the parent and all its single-threaded children on one CPU."""

import json
import os
import sys
from pathlib import Path
from statistics import median

from bench import SECOND, measure, order, sha


def collect():
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    assert os.sched_getaffinity(0) == {cpu}
    info = json.loads(Path("repeat/wsl/meta.json").read_text())
    for m in SECOND:
        for f in ("traffic", "libbomalloc_ffi.so"):
            p = Path("bin") / m / f
            assert sha(p) == info["binaries"][p.as_posix()]
    rows = []
    for k in order(True, SECOND):
        _, c, _, m = k
        if c in ("hot", "mix", "query", "resize"):
            rows.append(dict(key=k, **measure(c, m, os.environ)))
    with Path("pinned.json").open("x") as f:
        f.write('{"cpu":' + str(cpu) + ',"rows":[\n')
        f.write(",\n".join(json.dumps(r) for r in rows))
        f.write("\n]}\n")


def check():
    info = json.loads(Path("pinned.json").read_text())
    rows = info["rows"]
    print("CPU", info["cpu"])
    tests = ["hot", "mix", "query", "resize"]
    assert [r["key"] for r in rows] == [k for k in order(True, SECOND) if k[1] in tests]
    for r in rows:
        assert r["elapsed_ns"] > 0 and r["checksum"] == 17 * r["operations"]
        assert (
            r["operations"]
            == dict(hot=4194304, mix=2097152, query=2097152, resize=131072)[r["key"][1]]
        )
    for c in tests:
        base, _, host, size = (
            [r["elapsed_ns"] / r["operations"] for r in rows if r["key"][1::2] == [c, m]]
            for m in SECOND
        )
        print(c, *(round(median(series), 2) for series in (base, host, size)))
        for other in [base, host]:
            shifts = [100 * (x / y - 1) for x, y in zip(size, other)]
            print(round(median(shifts), 1), sum(x < 0 for x in shifts))


if __name__ == "__main__":
    if "--run" in sys.argv:
        collect()
    check()
