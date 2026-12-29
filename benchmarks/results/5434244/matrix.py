"""Schedule one process per cell, with a balanced rotation within each workload."""

import json, os, platform, random, subprocess, sys, time
from pathlib import Path

root = Path(__file__).resolve().parent
bench = root / "benchmarks" if (root / "benchmarks").is_dir() else root.parents[1]
sys.path[:0] = [str(bench), str(bench / "experiments")]
import run, span, lab

B = Path("bin")


def hashes():
    return {str(p): lab.hash_file(p) for p in B.rglob("*") if p.is_file()}


def plan(host=platform.system()):
    rng = random.Random(5434244)
    groups = {}
    for pair in run.CASES + run.RESIZE_CASES:
        groups[("main", *pair)] = run.EXTENDED + (
            [] if pair[0] in run.C_ABI else ["ferroc", "talc"]
        )
    for c, n in run.CASES:
        if c in (
            "bulk",
            "small-random",
            "mixed",
            "latency",
            "hot",
            "remote",
            "striped",
            "shuffled",
            "handoff",
            "ring",
            "burst",
            "idle-mixed",
            "c-hot",
            "c-mixed",
            "c-resize",
        ):
            groups["cache", c, n] = ["old", "bo"]
    for n in (0, 16, 64, 256):
        groups["ffi", str(n), 1] = ["unwind", "abort"]
    orders = {k: rng.sample(v, len(v)) for k, v in groups.items()}
    # Eight native rotations, six C rotations, four AB/BA pairs.
    for i in range(8):
        for k in rng.sample(list(groups), len(groups)):
            g, c, n = k
            v = orders[k]
            if i >= 6 and len(v) == 6:
                continue
            for j in range(len(v)):
                a = v[(i + j) % len(v)]
                d = B / "old" if a == "old" else B
                if g == "ffi":
                    cmd = [run.executable(B / a, "client"), c]
                else:
                    cmd = run.command(d, "bo" if a == "old" else a, c, n, 4)
                    if a in ("ferroc", "talc") and c not in run.APPS:
                        cmd[0] = run.executable(B, "rust-peers")
                yield (g, c, n, i + 1, j + 1, a), cmd
    for r, g, c, j, a in lab.schedule(span.plan(host), 12, lab.SEED):
        yield (g, c, 1, r, j, a), [
            run.executable(B, "address-span"),
            g,
            *([c, a] if g == "spread" else [a, c]),
        ]


def main():
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    raw = out / "samples.jsonl"
    info = out / "environment.json"
    h = hashes()
    if not info.exists():
        info.write_text(
            json.dumps(
                dict(
                    os=platform.platform(),
                    cpu=run.cpu_model(),
                    cpus=os.cpu_count(),
                    compiler=(B / "compiler").read_text(),
                    hashes=h,
                    start=time.time(),
                    scale=4,
                ),
                indent=2,
            )
        )
    meta = json.loads(info.read_text())
    assert h == meta["hashes"] and meta["os"] == platform.platform()
    rows = raw.read_text().splitlines() if raw.exists() else []
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            (
                "MALLOC_",
                "Malloc",
                "MIMALLOC_",
                "JEMALLOC_",
                "_RJEM_",
                "DYLD_",
                "LD_PRELOAD",
            )
        )
    }
    with raw.open("a") as f:
        for i, (key, cmd) in enumerate(plan()):
            if i < len(rows):
                assert json.loads(rows[i])["key"] == list(key)
                continue
            if i % 100 == 0:
                print(i, key, flush=True)
            data = json.loads(
                subprocess.check_output(cmd, env=env, text=True, timeout=180)
            )
            if key[0] in ("wide", "spread", "policy"):
                data.update(group=key[0], case=key[1], mode=key[-1])
                span.validate(data, platform.system())
            print(
                json.dumps(dict(key=key, **data), separators=(",", ":")),
                file=f,
                flush=True,
            )
    assert hashes() == h
    meta.update(end=time.time(), sha256=lab.hash_file(raw))
    info.write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
