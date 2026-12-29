"""Exercise both the negative control and the corrected shared-cache variant."""

import os
import subprocess
from pathlib import Path

from variant import FFI, template, variant


def check(mode):
    try:
        variant(mode)
        with (Path("crates") / FFI).open("a") as f:
            f.write(template("shared-test"))
        r = subprocess.run(
            [
                "cargo",
                "test",
                "--release",
                "--offline",
                "--locked",
                "-p",
                "bomalloc-ffi",
                "--lib",
                "resize_then_reuse_as_c",
            ],
            capture_output=True,
            text=True,
        )
        print(r.stdout, flush=True)
        if mode == "unified":
            assert r.returncode and "left: 20480" in r.stdout and "right: 8192" in r.stdout, (
                r.stderr
            )
        else:
            assert not r.returncode and "1 passed" in r.stdout, r.stderr
    finally:
        variant("base")


if __name__ == "__main__":
    os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"
    for mode in ("unified", "shared"):
        check(mode)
