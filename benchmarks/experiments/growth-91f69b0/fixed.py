"""Use identical executable bytes for all DLLs and vary the hot allocation size."""

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path
from statistics import median

from matrix import PAIR, sha

DATA = Path("windows/fixed.json")
SIZES = ["original", 16, 32, 48, 64, 80, 128, 512, 4096, 8192]


def order():
    rng = random.Random(291235)
    for r in range(12):
        if r % 3 == 0:
            plans = {n: rng.sample(PAIR, 3) for n in SIZES}
        for n in rng.sample(SIZES, len(SIZES)):
            for i in range(3):
                yield [r + 1, n, plans[n][(r + i) % 3]]


def sample():
    from build import WIN, compile_c

    assert WIN and not DATA.exists()
    inventory = json.loads(Path("windows/packed.json").read_text())["binaries"]
    executable = Path("bin/base/traffic.exe")
    assert sha(executable) == inventory[executable.as_posix()]
    src = Path("traffic.c").read_text()
    assert src.count("ops = 4194304;") == 1 and src.count("Item t = {take(64), 64};") == 2
    src = src.replace("ops = 4194304;", "size_t n = (size_t)atoi(argv[1]);\n        ops = 4194304;")
    Path("fixed.c").write_text(src.replace("Item t = {take(64), 64};", "Item t = {take(n), n};", 1))
    compile_c(Path("bin"), "fixed", "/DDIAG=0")
    files = {}
    for m in PAIR:
        d = Path("bin") / m
        dll = d / "bomalloc_ffi.dll"
        assert sha(dll) == inventory[dll.as_posix()]
        for p, dest in [(executable, "original.exe"), (Path("bin/fixed.exe"), "fixed.exe")]:
            shutil.copy2(p, d / dest)
            assert sha(d / dest) == sha(p)
            files[dest] = sha(p)
    samples = []
    for r, n, m in order():
        prog = "original.exe" if n == "original" else "fixed.exe"
        out = subprocess.check_output(
            [Path("bin") / m / prog, str(n), "hot"], timeout=30, text=True
        )
        samples.append([r, n, m, *map(int, out.split())])
    with DATA.open("x", newline="\n") as f:
        save(f, files, samples)


def save(f, files, samples):
    f.write('{"files":' + json.dumps(files) + ',"samples":[\n')
    f.write(",\n".join(json.dumps(row) for row in samples))
    f.write("\n]}\n")


def check():
    obj = json.loads(DATA.read_text())
    inventory = json.loads(Path("windows/packed.json").read_text())["binaries"]
    assert obj["files"]["original.exe"] == inventory["bin/base/traffic.exe"]
    rows = obj["samples"]
    assert [row[:3] for row in rows] == list(order())
    for r, n, m, k, t, v, b in rows:
        assert k == 4194304 and v == 17 * k and t > 0 and b > 0
    for n in SIZES:
        a, b, p = (
            [t / k for _, size, mode, k, t, _, _ in rows if size == n and mode == m] for m in PAIR
        )
        print(
            n,
            *[round(median(group), 2) for group in [a, b, p]],
            *[round(median(100 * (x / y - 1) for x, y in zip(group, a)), 1) for group in [b, p]],
            sum(x > y for x, y in zip(p, a)),
        )


if __name__ == "__main__":
    if "--run" in sys.argv:
        sample()
    check()
