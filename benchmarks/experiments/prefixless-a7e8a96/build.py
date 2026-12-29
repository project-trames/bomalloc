"""Build public ABI variants and one shared diagnostic library."""

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from variant import PUBLIC, variant

WIN = os.name == "nt"
MAC = platform.system() == "Darwin"
EXT = ".exe" if WIN else ""
LIB = "bomalloc_ffi.dll" if WIN else "libbomalloc_ffi." + ("dylib" if MAC else "so")


def run(*args):
    subprocess.run(args, check=True)


def compile_c(dest, stem, *defines):
    if WIN:
        run(
            "cl",
            "/nologo",
            "/O2",
            "/std:c11",
            "/Iinclude",
            "/I.",
            *defines,
            stem + ".c",
            "/Fe:" + str(dest / (stem + EXT)),
            "target/release/bomalloc_ffi.dll.lib",
        )
    else:
        run(
            "cc",
            "-O3",
            "-std=c11",
            "-Iinclude",
            "-pthread",
            *defines,
            stem + ".c",
            "-L" + str(dest),
            "-lbomalloc_ffi",
            "-Wl,-rpath,$ORIGIN",
            "-o",
            dest / stem,
        )


def verify(mode):
    d = Path("bin") / mode
    for stem in ["abi", "scan", "stress"]:
        run(d / (stem + EXT))
    run(sys.executable, "checks/dynamic.py", d / LIB)


def build(mode):
    dest = Path("bin") / mode
    dest.mkdir(parents=True, exist_ok=True)
    variant(mode)
    run("cargo", "build-ffi", "--offline", "--locked")
    shutil.copy2(Path("target/release") / LIB, dest)
    if MAC:
        run("install_name_tool", "-id", "@loader_path/" + LIB, dest / LIB)
        run("codesign", "-fs", "-", dest / LIB)
    define = "/D" if WIN else "-D"
    compile_c(dest, "traffic", define + "DIAG=" + str(int(mode == "diag")))
    if mode == "diag":
        return
    capacity = mode not in ("base", "exact")
    pages = mode in ("unified", "shared", "trim", "hint")
    for source, stem in [("checks/abi.c", "abi"), ("sweep.c", "scan")]:
        body = Path(source).read_text()
        if WIN:
            body = body.replace("#include <pthread.h>", '#include "bo_threads.h"')
        if capacity:
            body = re.sub(r"(bo_malloc_usable_size\(\w+\))\s*==", r"\1 >=", body)
        Path(stem + ".c").write_text(body)
        compile_c(dest, stem)
    compile_c(
        dest,
        "stress",
        define + "UNIFIED=" + str(int(pages)),
        define + "CAPACITY=" + str(int(capacity)),
    )
    if mode == "hint":
        compile_c(dest, "shrink")
    if mode == "trim":
        for name in ("base", "shared", "trim"):
            compile_c(Path("bin") / name, "shrink")
    verify(mode)


if __name__ == "__main__":
    os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"
    if WIN:
        shutil.copyfile(
            "benchmarks/experiments/tail-c/followup/windows/bo_threads.h", "bo_threads.h"
        )
    try:
        for m in [sys.argv[1][2:]] if len(sys.argv) > 1 else PUBLIC + ["diag"]:
            print(m, flush=True)
            build(m)
    finally:
        variant("base")
    Path("bin/compiler.txt").write_bytes(subprocess.check_output(["rustc", "-Vv"]))
