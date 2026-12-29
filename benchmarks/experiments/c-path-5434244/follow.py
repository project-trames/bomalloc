"""Repeat split and base alongside resume. Separately vary free delay."""

import random
import sys
from pathlib import Path

from run_matrix import cmd, run


def schedule(win):
    cases = ["16", "64", "112", "113", "256", "0", "batch64"]
    if not win:
        cases += [
            "c-hot",
            "c-mixed",
            "c-resize",
            "sqlite",
            "hot1",
            "mixed4",
            "latency4",
            "small-random4",
        ]
    rng = random.Random(5434245)
    tests = {c: ["base", "split", "resume"] for c in cases}
    for a, b in [(64, 80), (112, 113), (128, 160)]:
        for lag in [0, 1, 1024]:
            tests[f"{a}/{b}/{lag}"] = ["base", "arith"]
    orders = {}
    for r in range(12):
        for c, modes in tests.items():
            if r % len(modes) == 0:
                orders[c] = rng.sample(modes, len(modes))
        for c in rng.sample(list(tests), len(tests)):
            n = len(tests[c])
            for i in range(n):
                yield [r + 1, c, i + 1, orders[c][(i + r) % n]]


def command(c, m, win):
    if "/" in c:
        return [Path("bin") / m / ("lag.exe" if win else "lag"), *c.split("/")]
    return cmd(c, m, win)


if __name__ == "__main__":
    run(sys.argv[1], "follow", schedule, command, ["base", "arith", "split", "resume"])
