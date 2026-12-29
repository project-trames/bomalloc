"""Exercise the stronger alignment and page metadata changes under Miri."""

import os
import subprocess
import sys
from pathlib import Path

from grow import FFI, apply, template

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "bound"
    capacity = {"bound": 4096, "packed": 128}[mode]
    os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"
    try:
        apply(mode)
        with (Path("crates") / FFI).open("a") as f:
            f.write(
                template("shared-test")
                + template("miri-tests").replace("NEIGHBOR_CAPACITY", str(capacity))
            )
        subprocess.run(
            [
                "cargo",
                "miri",
                "test",
                "--offline",
                "--locked",
                "-p",
                "bomalloc-ffi",
                "--lib",
                "--",
                "--test-threads=1",
            ],
            check=True,
        )
    finally:
        apply("base")
