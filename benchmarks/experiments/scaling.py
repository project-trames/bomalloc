#!/usr/bin/env python3
"""Alternate two source trees through the same uninstrumented fill benchmark."""
import argparse
import csv
from pathlib import Path
from statistics import median
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ["round", "order", "variant", "bytes", "segments", "ns_per_alloc"]
ROUNDS = 12
CASES = [(b, n) for b in (64, 4096, 4097, 4609, 131072, 1048576)
         for n in (1, 8, 32, 128, 512) if n <= 32 or b >= 131072]


def compile_pair(folder, prior, current):
    flags = ["rustc", "--edition=2024", "-C", "opt-level=3"]
    binaries = {}
    for name, root in (("prior", prior), ("current", current)):
        lib = folder / f"lib{name}.rlib"
        binaries[name] = folder / name
        subprocess.run([*flags, "--crate-name", "bomalloc_core", "--crate-type", "rlib",
                        root / "crates/bomalloc-core/src/lib.rs", "-o", lib], check=True)
        subprocess.run([*flags, "--extern", f"bomalloc_core={lib}",
                        current / "crates/bomalloc-core/benches/scaling.rs",
                        "-o", binaries[name]], check=True)
    return binaries


def schedule():
    for r in range(ROUNDS):
        for order, name in enumerate(("prior", "current")[::1 if r % 2 == 0 else -1]):
            yield r, order, name


def record(path, prior, current):
    with tempfile.TemporaryDirectory() as tmp:
        binaries = compile_pair(Path(tmp), prior, current)
        with path.open("x", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(FIELDS)
            for r, order, name in schedule():
                output = subprocess.check_output([binaries[name]], text=True)
                for row in csv.DictReader(output.splitlines()):
                    writer.writerow([r, order, name, row["bytes"], row["segments"],
                                     row["median_ns_per_alloc"]])


def read(path):
    data = {case: {"prior": [], "current": []} for case in CASES}
    with path.open(newline="") as f:
        rows = csv.reader(f)
        if next(rows, None) != FIELDS:
            raise ValueError(f"invalid header in {path}")
        for r, order, name in schedule():
            for size, n in CASES:
                row = next(rows, [])
                if len(row) != 6 or row[:5] != [str(r), str(order), name, str(size), str(n)]:
                    raise ValueError(f"invalid pair in {path} at round {r}")
                ns = float(row[5])
                if not 0 < ns < float("inf"):
                    raise ValueError("invalid time")
                data[size, n][name].append(ns)
        if next(rows, None) is not None:
            raise ValueError("extra timing")
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--prior", type=Path, help="record against this tree, omit to read a CSV")
    cli.add_argument("--current", type=Path, default=ROOT)
    args = cli.parse_args()
    if args.prior:
        record(args.output, args.prior, args.current)
    print("bytes segments prior_ns current_ns speedup wins")
    for key, samples in read(args.output).items():
        old, new = samples["prior"], samples["current"]
        a, b = median(old), median(new)
        print(*key, round(a, 2), round(b, 2), round(a / b, 3),
              sum(p > q for p, q in zip(old, new)))
