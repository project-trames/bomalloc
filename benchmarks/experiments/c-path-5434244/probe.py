import json
import os
import random
import subprocess
import sys
from pathlib import Path

from run_matrix import sha
from variants import MODES

D = ["ctx", "borrow", "sized", "pad", "prefix", "slice"]


def schedule():
    rng = random.Random(4001)
    for r in range(12):
        tests = {c: D for c in ("hot", "small")}
        if r < 10:
            tests.update(
                {
                    f"{a}/{b}/{mode}": MODES
                    for a, b in [(64, 80), (112, 113), (128, 160)]
                    for mode in range(3)
                }
            )
        if r == 0:
            orders = {}
        for c, names in tests.items():
            if r % len(names) == 0:
                orders[c] = rng.sample(names, len(names))
        for c in rng.sample(list(tests), len(tests)):
            for j in range(len(tests[c])):
                yield [r + 1, c, j + 1, orders[c][(j + r) % len(tests[c])]]


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    win = os.name == "nt"
    control = "control.exe" if win else "control"
    order = "order.exe" if win else "order"
    if win:
        # Reuse the same Windows clock as the lag driver.
        source = Path("order.c").read_text()
        clock = Path("lag.c").read_text().split("int main", 1)[0]
        Path("order-win.c").write_text(clock + source[source.index("int main") :])
    for m in MODES:
        d = Path("bin") / m
        if (d / order).exists():
            continue
        if win:
            subprocess.run(
                [
                    "cl",
                    "/nologo",
                    "/O2",
                    "/std:c11",
                    "/Iinclude",
                    "order-win.c",
                    "/Fe:" + str(d / order),
                    "target/release/bomalloc_ffi.dll.lib",
                ],
                check=True,
            )
        else:
            subprocess.run(
                [
                    "cc",
                    "-O3",
                    "-std=c11",
                    "-Iinclude",
                    "order.c",
                    "-L" + str(d),
                    "-lbomalloc_ffi",
                    "-Wl,-rpath,$ORIGIN",
                    "-o",
                    d / "order",
                ],
                check=True,
            )
    with (out / "probe.jsonl").open("x", newline="\n") as f:
        for key in schedule():
            r, c, j, m = key
            args = (
                ["./" + control, m, c, "4"] if m in D else ["bin/" + m + "/" + order, *c.split("/")]
            )
            data = json.loads(subprocess.check_output(args))
            assert data["checksum"] == 17 * data["operations"] and data["elapsed_ns"] > 0
            print(json.dumps(dict(key=key, **data), separators=(",", ":")), file=f, flush=True)
    (out / "probe.json").write_text(
        json.dumps(
            {
                p.as_posix(): sha(p)
                for p in [Path(control), out / "probe.jsonl", *Path("bin").glob("*/" + order)]
            },
            indent=2,
        )
        + "\n"
    )
