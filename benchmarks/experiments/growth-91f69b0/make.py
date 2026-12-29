"""Build each isolated variant; reuse the first study's C verification."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from build import EXT, LIB, MAC, WIN, compile_c, run, verify

from grow import apply
from matrix import MODES


def make(m, suite):
    apply(m)
    d = Path("bin") / m
    d.mkdir(parents=True, exist_ok=True)
    run("cargo", "build-ffi", "--offline", "--locked")
    shutil.copy2(Path("target/release") / LIB, d)
    if MAC:
        run("install_name_tool", "-id", "@loader_path/" + LIB, d / LIB)
        run("codesign", "-fs", "-", d / LIB)
    flag = "/D" if WIN else "-D"
    for source, stem in [("checks/abi.c", "abi"), ("sweep.c", "scan")]:
        body = Path(source).read_text()
        if WIN:
            body = body.replace("#include <pthread.h>", '#include "bo_threads.h"')
        if m != "base":
            body = re.sub(r"(bo_malloc_usable_size\(\w+\))\s*==", r"\1 >=", body)
        Path(stem + ".c").write_text(body)
        compile_c(d, stem)
    value = str(int(m != "base"))
    compile_c(d, "stress", flag + "UNIFIED=" + value, flag + "CAPACITY=" + value)
    compile_c(d, "traffic", flag + "DIAG=0")
    verify(m)
    compile_c(
        d,
        "paths",
        flag + "INPLACE=" + str(int(m in ("once", "combo", "bound", "packed"))),
        flag + "MARKED=" + str(int(m in ("mark", "combo", "bound", "packed"))),
    )
    compile_c(d, "pressure")
    run(d / ("paths" + EXT))
    if suite:
        run(
            "cargo",
            "build",
            "-j4",
            "--offline",
            "--locked",
            "--release",
            "--manifest-path",
            "benchmarks/Cargo.toml",
            "--bin",
            "c-api",
            "--bin",
            "bomalloc-compare",
        )
        for prog in ("c-api", "bomalloc-compare"):
            shutil.copy2(Path("benchmarks/target/release") / prog, d / prog)


if __name__ == "__main__":
    os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"
    if WIN:
        shutil.copyfile(
            "benchmarks/experiments/tail-c/followup/windows/bo_threads.h", "bo_threads.h"
        )
    try:
        for m in ["packed"] if "--packed" in sys.argv else MODES:
            print(m, flush=True)
            make(
                m,
                not WIN and m in ("base", "hint", "bound", "packed") and "--native" not in sys.argv,
            )
    finally:
        apply("base")
    Path("bin/compiler.txt").write_bytes(subprocess.check_output(["rustc", "-Vv"]))
