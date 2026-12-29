"""Build the resume variant after the main and diagnostic runs."""

import os
from pathlib import Path

from build import apply, build, run

if __name__ == "__main__":
    os.environ.update(CARGO_NET_OFFLINE="true", CARGO_BUILD_JOBS="5")
    win = os.name == "nt"
    try:
        build("resume", not win)
    finally:
        apply("base")
    for mode in ["base", "arith"]:
        d = Path("bin") / mode
        if win:
            run(
                "cl",
                "/nologo",
                "/O2",
                "/std:c11",
                "/Iinclude",
                "lag.c",
                "/Fe:" + str(d / "lag.exe"),
                "target/release/bomalloc_ffi.dll.lib",
            )
        else:
            run(
                "cc",
                "-O3",
                "-std=c11",
                "-Iinclude",
                "lag.c",
                "-L" + str(d),
                "-lbomalloc_ffi",
                "-Wl,-rpath,$ORIGIN",
                "-o",
                d / "lag",
            )
