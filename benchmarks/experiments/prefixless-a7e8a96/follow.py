"""Pair each successive prototype directly against the unmodified baseline."""

import random
import subprocess
import sys
from pathlib import Path

from build import EXT
from run import COMMON, EXTRA, main

PAIR = ["base", "marker"]


def plan(pair=PAIR):
    rng = random.Random(292902)
    cases = COMMON + EXTRA
    for r in range(12):
        if not r % 2:
            order = {case: rng.sample(pair, 2) for case in cases}
        for c in rng.sample(cases, len(cases)):
            for i in range(2):
                yield [r + 1, "abi", c, i + 1, order[c][(i + r) % 2]]


if __name__ == "__main__":
    host = sys.argv[1]
    mode = sys.argv[2][2:] if len(sys.argv) > 2 else "marker"
    assert mode in {"marker", "unified", "shared", "trim", "hint"}
    study = "follow" if mode == "marker" else mode
    pair = ["base", mode]
    main(host, study, pair, lambda: plan(pair))
    scans = {"trim": ("base", "shared", "trim"), "hint": ("hint",)}
    for name in scans.get(mode, ()):
        data = subprocess.check_output([Path("bin") / name / ("shrink" + EXT)], text=True)
        path = Path(host) / ("shrink-" + name + ".csv")
        path.write_bytes(("item,bytes\n" + data).encode())
