#!/usr/bin/env python3
"""Validate archived lab control and alternate publication trials."""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

import pending
import lab
import scaling
from experiments import evidence

ROOT = Path(__file__).resolve().parent
HOSTS = {"darwin-arm64": ("Darwin", "arm64"), "linux-arm64": ("Linux", "aarch64")}


def windows_cache():
    with (ROOT / "windows-cache.csv").open(newline="") as raw:
        rows = list(csv.DictReader(raw))
    expected = {(revision, "x86_64-pc-windows-" + target, mode)
                for revision in ("405bae6", "88e4c18")
                for target in ("msvc", "gnu")
                for mode in ("explicit", "rust_tls", "hosted")}
    observed = {(r["revision"][:7], r["target"], r["path"]) for r in rows}
    if observed != expected or len(rows) != len(expected):
        raise ValueError("incomplete Windows cache diagnostics")
    for r in rows:
        times = [int(r[f"rank_{i}_total_ns"]) for i in range(1, 10)]
        if (times != sorted(times) or times[0] <= 0 or int(r["pairs"]) != 1 << 20
                or f'{times[4] / int(r["pairs"]):.2f}' != r["median_ns_per_pair"]):
            raise ValueError("inconsistent cache timing")
    print("Windows cache access", len(rows), "cases with 9 samples each")


def check(directory, *, variants=False, current=False):
    versions = set()
    hosts = HOSTS.copy()
    if directory == "current":
        hosts.update({name: HOSTS[host] for name, host in evidence.FIRST.items()})
    for host, platform in hosts.items():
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
    windows_cache()
    rust = ROOT.parent / "rust-peers"
    rust_versions = set()
    for host, machine in HOSTS.items():
        meta = json.loads((rust / host / "environment.json").read_text())
        if (meta["os"], meta["arch"]) != machine:
            raise ValueError(f"wrong Rust comparison host for {host}")
        rust_versions.add(meta["source_sha256"])
        subprocess.run([sys.executable, "-B", rust / "trial.py", rust / host, "--check",
                        *(["--verify-source"] if args.verify_source else [])], check=True)
    if len(rust_versions) != 1:
        raise ValueError("different Rust comparison sources")
    check("a03f834")
    check("current", current=args.verify_source)
    check("pending", variants=True)
    refill = ROOT / "refill"
    builds = set()
    for host, machine in HOSTS.items():
        meta = json.loads((refill / host / "environment.json").read_text())
        if (meta["os"], meta["arch"]) != machine:
            raise ValueError(f"wrong page reserve trial for {host}")
        builds.add((*meta["source_sha256"], *meta["runner_sha256"]))
        subprocess.run([sys.executable, "-B", refill / "trial.py", refill / host,
                        *(["--verify-source"] if args.verify_source else [])], check=True)
    if len(builds) != 1:
        raise ValueError("different page reserve trial sources")
    prefix = ROOT / "prefix"
    versions = set()
    for host, machine in HOSTS.items():
        meta = json.loads((prefix / host / "environment.json").read_text())
        if ((meta["host"], meta["arch"]) != machine or
                (meta["rounds"], meta["scale"]) != (16, 4)):
            raise ValueError(f"wrong C prefix trial for {host}")
        versions.add(meta["source_sha256"])
        subprocess.run([sys.executable, "-B", prefix / "run_trial.py", "--check", prefix / host,
                        *(["--verify-source"] if args.verify_source else [])], check=True)
        pairs = scaling.read(ROOT / "scaling" / f"{host}.csv")
        print("scaling", host, len(pairs), "cases", scaling.ROUNDS, "paired rounds")
    if len(versions) != 1:
        raise ValueError("different C prefix sources")
