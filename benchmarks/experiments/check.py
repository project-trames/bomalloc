#!/usr/bin/env python3
"""Validate archived lab control and alternate publication trials."""
import argparse
import json
from pathlib import Path

import pending
import lab
import scaling

ROOT = Path(__file__).resolve().parent
HOSTS = {"darwin-arm64": ("Darwin", "arm64"), "linux-arm64": ("Linux", "aarch64")}


def check(directory, *, variants=False, current=False):
    versions = set()
    for host, platform in HOSTS.items():
        folder = ROOT / directory / host
        if variants:
            meta, observed, trials = pending.read(folder, current)
            versions.add((meta["revision"], meta["scripts"]))
            machine = meta["host"], meta["arch"]
            for v in pending.CONFIG:
                row = observed["order", "1", v]
                n = row["operations"]
                d = row["counters"]
                if v == "one" and d["published"] != n:
                    raise ValueError("expected alternating single-bit publications")
                if v == "four-wide" and d["published"] * 16 != n:
                    raise ValueError("aligned four-source grouping failed")
        else:
            meta, observed, trials = lab.read(folder, current)
            versions.add((meta["source_sha256"], meta["runner_sha256"]))
            machine = meta["os"], meta["arch"]
            if directory == "current":
                reference = json.loads((ROOT.parent / "results" / host / "environment.json").read_text())
                if any(meta[k] != reference[k] for k in
                       ("source_sha256", "page_bytes", "cpus", "os_release", "rustc", "rustflags")):
                    raise ValueError(f"lab and comparison sources or machine differ for {host}")
            if meta["groups"] != list(lab.GROUPS):
                raise ValueError("incomplete diagnostic matrix")
        if machine != platform or (meta["rounds"], meta["scale"], meta["seed"]) != (12, 4, lab.SEED):
            raise ValueError(f"unmatched configuration in {folder}")
        print(directory, host, len(observed), "diagnostics", sum(map(len, trials.values())), "timed")
    if len(versions) != 1:
        raise ValueError(f"mixed sources in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-source", action="store_true",
                        help="compare current lab records with this checkout")
    args = parser.parse_args()
    check("a03f834")
    check("current", current=args.verify_source)
    check("pending", variants=True)
    for host in HOSTS:
        pairs = scaling.read(ROOT / "scaling" / f"{host}.csv")
        print("scaling", host, len(pairs), "cases", scaling.ROUNDS, "paired rounds")
