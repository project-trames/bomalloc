"""Run from a scratch directory after building via build.sh."""
import csv
import itertools
import json
import random
import subprocess

CASES = ("sqlite", "dyn-sqlite", "replay", "c-hot", "c-mixed", "c-resize",
         "dll64", "dllmixed", "burst64", "burst8192", "burst131072")
ROUNDS = 60
SEED = 81435
SQL = 126275638


def run(case, label):
    variant = "once" if label == "once" else "base"
    lib = f"bin/{variant}-lib/"
    if case in ("dyn-sqlite", "replay"):
        replay = case == "replay"
        cmd = ["bin/sql-control", f"bin/{variant}.dylib",
               "replay" if replay else "sqlite", "48" if replay else "4"]
    elif case.startswith("dll"):
        cmd = [lib + "client", "64" if case == "dll64" else "0"]
    elif case.startswith("burst"):
        cmd = [lib + "burst", case[5:]]
    else:
        cmd = ["bin/" + variant, "bo", case, "4"]
    out = subprocess.check_output(cmd, timeout=30)
    if case.startswith("burst"):
        elapsed, checksum = map(int, out.split())
        operations = 2097152 if case == "burst64" else 262144
        assert checksum == operations * 46
        return operations, checksum, elapsed, 0
    row = json.loads(out)
    if case.endswith("sqlite"):
        assert row["checksum"] == SQL * 4
    elif case == "replay":
        assert row["m_r_f_s"] == [25079, 18, 25079, 53185]
        assert row["sql"] == SQL
    return row["operations"], row["checksum"], row["elapsed_ns"], row.get("trace", 0)


def schedule():
    rand = random.Random(SEED)
    for block in range(0, ROUNDS, 6):
        orders = {}
        for case in CASES:
            perms = list(itertools.permutations(["base", "control", "once"]))
            rand.shuffle(perms)
            orders[case] = perms
        for offset in range(6):
            cases = list(CASES)
            rand.shuffle(cases)
            for case in cases:
                for position, label in enumerate(orders[case][offset], 1):
                    yield block + offset + 1, case, position, label


if __name__ == "__main__":
    with open("trial.csv", "x", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow("round case position label operations checksum elapsed_ns trace".split())
        for row in schedule():
            n, case, position, label = row
            writer.writerow([*row, *run(case, label)])
            out.flush()
