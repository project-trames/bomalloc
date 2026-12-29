"""Package C as usual. Also link the regular Rust libraries with the C rlib."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from build import EXT, WIN, run
from isolate import MODES, check_rust, setup
from prepare import create
from variant import edit

os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"


def prepare():
    create()
    # Only alter the generator's import. Reuse ABI, full capacity and path checks.
    s = Path("make_lanes.py").read_text()
    s = edit(s, "from lanes import generate as apply", "from isolate import setup as apply")
    s = edit(s, "from bench import MODES", "from isolate import MODES")
    Path("scope_build.py").write_text(s)
    if WIN:
        shutil.copyfile(
            "benchmarks/experiments/tail-c/followup/windows/bo_threads.h", "bo_threads.h"
        )
    p = Path("crates/dual")
    (p / "src").mkdir(exist_ok=True, parents=True)
    shutil.copyfile("dual.rs.in", p / "src/main.rs")
    (p / "Cargo.toml").write_text("""[package]
name = "dual"
version = "0.0.0"
edition = "2024"
publish = false

[dependencies]
bomalloc = { path = "../bomalloc" }
bomalloc-ffi = { path = "../bomalloc-ffi" }
""")
    manifest = Path("Cargo.toml")
    anchor = '"crates/bomalloc-ffi"]'
    if anchor in manifest.read_text():
        manifest.write_text(
            edit(manifest.read_text(), anchor, '"crates/bomalloc-ffi", "crates/dual"]')
        )


def locked(mode):
    setup(mode)
    for f in [Path("Cargo.toml"), Path("benchmarks/Cargo.toml")]:
        lock = f.with_name("Cargo.lock")

        def registry():
            return sorted(s for s in lock.read_text().split("[[package]]") if "source =" in s)

        before = registry()
        subprocess.run(
            ["cargo", "metadata", "--offline", "--format-version", "1", "--manifest-path", f],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        assert registry() == before


def build(mode, suite):
    from scope_build import make

    locked(mode)
    make(mode, suite)
    out = Path("bin") / mode
    logs = subprocess.check_output(
        [
            "cargo",
            "build",
            "--offline",
            "--locked",
            "--release",
            "-p",
            "dual",
            "--message-format=json",
        ],
        text=True,
    )
    hashes = {}
    for row in map(json.loads, logs.splitlines()):
        if row["reason"] == "compiler-artifact" and row["target"]["name"] in [
            "bomalloc",
            "bomalloc_core",
        ]:
            path = next(Path(f) for f in row["filenames"] if f.endswith(".rlib"))
            hashes[row["target"]["name"]] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(hashes) == 2
    (out / "rust.json").write_bytes((json.dumps(hashes, sort_keys=True) + "\n").encode())
    shutil.copyfile(Path("target/release") / ("dual" + EXT), out / ("dual" + EXT))
    (out / ("dual" + EXT)).chmod(0o755)
    run(out / ("dual" + EXT), "check", mode)
    check_rust()


if __name__ == "__main__":
    prepare()
    try:
        for mode in MODES:
            print(mode, flush=True)
            build(mode, not WIN and "--native" not in sys.argv)
    finally:
        locked("base")
    Path("bin/compiler.txt").write_bytes(subprocess.check_output(["rustc", "-Vv"]))
