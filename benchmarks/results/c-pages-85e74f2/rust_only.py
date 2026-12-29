"""Run the same Rust rechecks without linking or enabling the C adapter."""
import json
import os
from pathlib import Path
import subprocess
import sys

from clients import digest
from repeat import schedule


def collect(folder, host):
    ext = ".exe" if os.name == "nt" else ""
    bins = {"old": folder / ("85e74f2" + ext), "bo": folder / ("6855d41" + ext)}
    hashes = {p.name: digest(p) for p in bins.values()}
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("MALLOC_", "Malloc", "DYLD_", "LD_", "MIMALLOC_", "JEMALLOC_", "_RJEM_"))}
    path = Path(host) / "rust.jsonl"
    with path.open("x") as f:
        for k in schedule():
            _, c, n, _, mode = k
            if c.startswith("c-"):
                continue
            cmd = [bins[mode], "bo", c, str(n), "16"]
            row = json.loads(subprocess.check_output(cmd, env=env, timeout=90))
            print(json.dumps(dict(key=k, **row), separators=(",", ":")), file=f, flush=True)
    assert hashes == {p.name: digest(p) for p in bins.values()}
    path.with_suffix(".sha256").write_text(digest(path) + "\n")
    path.with_suffix(".json").write_text(json.dumps(hashes, indent=2) + "\n")


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve()
    if os.name == "nt":
        from affinity import K, check, initial, mask, me, selected
        collect(folder, "windows")
        try:
            check(K.SetProcessAffinityMask(me, selected))
            assert mask() == selected
            collect(folder, "windows-p")
        finally:
            check(K.SetProcessAffinityMask(me, initial))
    else:
        collect(folder, "mac")
