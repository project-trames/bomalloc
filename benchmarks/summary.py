#!/usr/bin/env python3
"""Audit complete trials and build the cross-platform tables and offline viewer."""
import argparse
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from statistics import median
from tempfile import TemporaryDirectory

import run
from experiments import evidence

HERE = Path(__file__).resolve().parent
BASE = HERE / "results"
PLATFORMS = evidence.PLATFORMS
PEERS = ("mimalloc", "jemalloc", "System")
EXTENDED = ("extended-darwin-arm64", "extended-linux-arm64")
MORE_PEERS = ("mimalloc", "jemalloc", "snmalloc", "rpmalloc", "System")
PERCENTILES = ("p50_ns", "p95_ns", "p99_ns", "p999_ns")


def load(directory, check=False):
    root = BASE / directory
    meta = json.loads((root / "environment.json").read_text())
    extended = directory in EXTENDED
    names = run.EXTENDED if extended else run.NAMES
    host = evidence.FIRST.get(directory, directory.removeprefix("extended-"))
    if ((meta["os"], meta["arch"]) != PLATFORMS[host]
            or meta.get("allocators", run.NAMES) != names
            or [tuple(case) for case in meta["cases"]] != run.CASES
            or meta.get("schema") != 2 or meta["rounds"] < len(names) or meta["rounds"] % len(names)
            or not meta.get("raw_sha256") or not meta.get("label")):
        raise ValueError(f"{directory} is not a complete balanced recording")
    groups = run.measurements(root, meta)
    if check:
        with TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            for filename in ("environment.json", "raw.csv"):
                copyfile(root / filename, scratch / filename)
            run.report(scratch)
            if (scratch / "README.md").read_text() != (root / "README.md").read_text():
                raise ValueError(f"regenerate {directory}/README.md")
    meta["work"] = [
        tuple(groups[case, threads, "bo"][0].get(k) for k in ("operations", "checksum", "requested", "kept"))
        for case, threads in run.CASES
    ]
    result = {"directory": directory, "label": meta["label"], "cpu": meta["cpu"],
              "cpus": meta["cpus"], "page": meta["page_bytes"], "rounds": meta["rounds"],
              "times": [], "latency": [], "memory": []}
    if extended:
        result["peers"] = MORE_PEERS
        result["label"] = evidence.LABELS[host] + " · 六家对照"
    for case, threads in run.CASES:
        cells = [groups[case, threads, a] for a in names]
        row = {"case": case, "threads": threads}
        if case == "latency":
            row["ns"] = [[median(r[k] for r in cell) for k in PERCENTILES] for cell in cells]
            result["latency"].append(row)
        elif case in run.MEMORY:
            row["payload"] = [cells[0][0][k] / 2**20 for k in ("requested", "kept")]
            for key, prefix in [("rss", ""), ("footprint", "fp_")]:
                if prefix and meta["os"] != "Darwin":
                    continue
                row[key] = [[median((r[prefix + k] - r[prefix + "before"]) / 2**20
                                    for r in cell) for k in run.POINTS[1:]] for cell in cells]
            result["memory"].append(row)
        else:
            row["suite"] = next(i for i, suite in enumerate(run.SUITES.values()) if case in suite)
            costs = [[r["elapsed_ns"] / r["operations"] for r in cell] for cell in cells]
            row["ns"] = [median(cell) for cell in costs]
            row["mad"] = [median(abs(t - m) for t in times) * 100 / m
                          for times, m in zip(costs, row["ns"])]
            row["ratios"] = [m / row["ns"][0] for m in row["ns"][1:]]
            row["wins"] = [sum(bo < peer for bo, peer in zip(costs[0], column))
                           for column in costs[1:]]
            result["times"].append(row)
    return meta, result


def counts(rows, peer):
    faster = sum(row["ratios"][peer] > 1.05 for row in rows)
    slower = sum(row["ratios"][peer] < 0.95 for row in rows)
    return f"{faster} / {len(rows) - faster - slower} / {slower}"


def tables(results, replicas=(), peers=PEERS):
    headers = " | ".join("vs " + p for p in peers)
    rule = "| --- |" + " ---: |" * (1 + len(peers))
    lines = ["# Cross-platform comparisons", "",
             "All counts show **faster / within 5% / slower** for bomalloc. "
             "The ratio is median peer time divided by median bomalloc time. "
             "Values above 1.05 favor bomalloc, values below 0.95 favor the peer. "
             "These descriptive bands are not statistical confidence intervals.", "",
             "The sampled latency and memory trials are separate. Different worker "
             "counts count separately. Workloads are correlated and have different "
             "units, so a count cannot predict the speedup of an application.", "",
             f"| Environment and group | Cases | {headers} |", rule]
    for data in results:
        rows = data["times"]
        for i, label in enumerate(["All throughput cases", *run.SUITES]):
            subset = [r for r in rows if i == 0 or r["suite"] == i - 1]
            section = f"[{data['label']}]({data['directory']}/README.md)" if not i else label
            values = " | ".join(counts(subset, p) for p in range(len(peers)))
            lines.append(f"| {section} | {len(subset)} | {values} |")
    if replicas:
        lines += ["", "## Repeatability", "",
                  "A first pass with large dispersion prompted a complete rerun. "
                  "The main tables use the second pass throughout. The original "
                  "reports and both passes in the offline chart include every case. "
                  "No per-case selection or pooling was used. Each pair ran the same "
                  "executables. The dispersion column is the median relative MAD "
                  "across 46 throughput cases and four allocators.", "",
                  "| Recording | Dispersion | vs mimalloc | vs jemalloc | vs System |",
                  "| --- | ---: | ---: | ---: | ---: |"]
        for earlier in replicas:
            host = evidence.FIRST[earlier["directory"]]
            later = next(r for r in results if r["directory"] == host)
            for label, d in [("first", earlier), ("second", later)]:
                rows = d["times"]
                spread = median(x for r in rows for x in r["mad"])
                groups = " | ".join(counts(rows, p) for p in range(len(peers)))
                lines.append(f"| [{evidence.LABELS[host]} · {label}]({d['directory']}/README.md) "
                             f"| {spread:.2f}% | {groups} |")
    lines += ["", "## Ratios and paired wins", "",
              "Each cell gives the throughput ratio and the number of rounds "
              "in which bomalloc took less time than the peer. A ratio near "
              "one can change sign across runs. Consult the per-platform "
              "tables for median absolute deviations, units and raw times.", ""]
    for data in results:
        lines += [f"### {data['label']}", "",
                  f"| Case | Workers | {headers} |", rule]
        for r in data["times"]:
            cells = " | ".join(f"{ratio:.2f}× ({wins}/{data['rounds']})"
                               for ratio, wins in zip(r["ratios"], r["wins"]))
            lines.append(f"| {r['case']} | {r['threads']} | {cells} |")
        lines.append("")
    return "\n".join(lines)


def generate(check=False, verify_source=False, verify_extended=False):
    meta, data = zip(*(load(directory, check) for directory in PLATFORMS))
    for field in ("source_sha256", "runner_sha256", "seed", "rounds", "scale", "sqlite", "work"):
        if any(m[field] != meta[0][field] for m in meta[1:]):
            raise ValueError(f"mismatched {field}")
    if verify_source and (meta[0]["source_sha256"] != run.digest()
                          or meta[0]["runner_sha256"] != hashlib.sha256(Path(run.__file__).read_bytes()).hexdigest()):
        raise ValueError("recorded sources or runner differ from this checkout")
    scripts = {}
    for m, d in zip(meta, data):
        d.update(evidence.load(d["directory"], m, scripts, verify_source))
    replicas = []
    reference = {d["directory"]: m for m, d in zip(meta, data)}
    for first, host in evidence.FIRST.items():
        m, d = load(first, check)
        evidence.compare_recordings(m, reference[host])
        d.update(evidence.load(first, m, scripts, verify_source))
        d["label"] += " · 首批留样"
        replicas.append(d)
    extra, six = zip(*(load(directory, check) for directory in EXTENDED))
    for field in ("source_sha256", "runner_sha256", "seed", "rounds", "scale", "sqlite", "work"):
        if any(m[field] != extra[0][field] for m in extra[1:]):
            raise ValueError(f"extended trials differ in {field}")
    if verify_extended and (extra[0]["source_sha256"] != run.digest()
                            or extra[0]["runner_sha256"] != hashlib.sha256(Path(run.__file__).read_bytes()).hexdigest()):
        raise ValueError("extended sources or runner differ from this checkout")
    body = json.dumps([*data, *six, *replicas], separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    html = (HERE / "viewer.html.in").read_text().replace("__RECORDINGS__", body)
    for path, content in [(BASE / "tables.md", tables(data, replicas)), (BASE / "index.html", html),
                          (BASE / "extended.md", tables(six, peers=MORE_PEERS)),
                          (evidence.HERE / "address.md", evidence.address_tables(data)),
                          (evidence.HERE / "mapping.md", evidence.mapping_tables(data))]:
        if check:
            if path.read_text() != content:
                raise ValueError(f"regenerate {path}")
        else:
            path.write_text(content)
    samples = len(run.CASES) * len(run.NAMES) * meta[0]["rounds"]
    print(f"Verified {len(data)} environments, {len(run.CASES)} cases, "
          f"{len(data) * samples} primary samples and {len(replicas) * samples} repeat samples"
          " plus address-space and Linux mapping trials")
    print(f"Verified {len(six)} six-allocator trials, "
          f"{len(six) * len(run.CASES) * len(run.EXTENDED) * extra[0]['rounds']} samples")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if a generated report is stale")
    parser.add_argument("--verify-source", action="store_true", help="also compare with the checked-out sources")
    parser.add_argument("--verify-extended", action="store_true", help="verify the six-way source and runner hashes")
    args = parser.parse_args()
    generate(args.check, args.verify_source, args.verify_extended)
