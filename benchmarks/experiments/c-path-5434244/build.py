import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from variants import MODES, apply


def run(*args):
    subprocess.run(args, check=True)


def build(m, bench):
    apply(m)
    dest = Path("bin") / m
    dest.mkdir(parents=True, exist_ok=True)
    win = os.name == "nt"
    mac = platform.system() == "Darwin"
    release = Path("target/release")
    if bench:
        run(
            "cargo",
            "build",
            "--locked",
            "--release",
            "--manifest-path",
            "benchmarks/Cargo.toml",
            "--bin",
            "c-api",
            "--bin",
            "bomalloc-compare",
        )
        for b in ["c-api", "bomalloc-compare"]:
            shutil.copy2("benchmarks/target/release/" + b, dest)
    run("cargo", "build-ffi", "--locked")
    lib = "bomalloc_ffi.dll" if win else "libbomalloc_ffi." + ("dylib" if mac else "so")
    shutil.copy2(release / lib, dest)
    if mac:
        run("install_name_tool", "-id", "@loader_path/" + lib, dest / lib)
        run("codesign", "-fs", "-", dest / lib)
    for c in ["client", "burst", "abi", "sweep"]:
        if win:
            run(
                "cl",
                "/nologo",
                "/O2",
                "/std:c11",
                "/Iinclude",
                c + ".c",
                "/Fe:" + str(dest / (c + ".exe")),
                release / "bomalloc_ffi.dll.lib",
            )
        else:
            run(
                "cc",
                "-O3",
                "-std=c11",
                "-Iinclude",
                "-pthread",
                "checks/abi.c" if c == "abi" else c + ".c",
                "-L" + str(dest),
                "-lbomalloc_ffi",
                "-Wl,-rpath,$ORIGIN",
                "-o",
                dest / c,
            )
    if not win:
        run(
            "cc",
            "-std=c11",
            "-Iinclude",
            "-pthread",
            "checks/abi.c",
            release / "libbomalloc_ffi.a",
            "-ldl",
            "-lm",
            "-o",
            dest / "static-abi",
        )
        run(dest / "static-abi")
    run(dest / ("sweep.exe" if win else "sweep"))
    run(dest / ("abi.exe" if win else "abi"))
    run(sys.executable, "checks/dynamic.py", dest / lib)


if __name__ == "__main__":
    os.environ.update(CARGO_NET_OFFLINE="true", CARGO_BUILD_JOBS="5")
    try:
        for m in MODES:
            print(m, flush=True)
            build(m, os.name != "nt")
    finally:
        apply("base")
    Path("bin/compiler.txt").write_bytes(subprocess.check_output(["rustc", "-Vv"]))
