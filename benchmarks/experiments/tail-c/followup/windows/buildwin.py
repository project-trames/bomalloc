"""Windows native trial builder. Use the x64 VS developer prompt, with sources in bundle."""
import shutil
import subprocess
import sys
from pathlib import Path


def run(*args):
    print(*args, flush=True)
    subprocess.run(args, check=True)


def cargo(variant, src, *args):
    run("cargo", "+nightly-2026-10-16", "build", "--release", "--locked", "--offline",
        "--manifest-path", src / "Cargo.toml", "--target-dir", Path("fresh-" + variant).resolve(), *args)


def main(variant):
    src = Path("bundle") / variant
    dst = Path("bin") / variant
    target = Path("fresh-" + variant)
    if target.exists():
        raise FileExistsError(f"Use a fresh target directory for each source tree: {target}")
    release = target / "release"
    dst.mkdir(parents=True, exist_ok=True)
    if variant in ("base", "once", "hold"):
        cargo(variant, src, "-p", "bomalloc-ffi")
        lib = release / "bomalloc_ffi.dll.lib"
        shutil.copy2(release / "bomalloc_ffi.dll", dst)
        for driver in ["client", "burst", "abi"]:
            exe = dst / (driver + ".exe")
            run("cl", "/nologo", "/O2", "/std:c11", "/I" + str(src / "include"),
                driver + ".c", "/Fe:" + str(exe), lib)
            assert b"bomalloc_ffi.dll" in subprocess.check_output(["dumpbin", "/imports", exe])
        run(dst / "abi.exe")
        run(sys.executable, "dynamic.py", dst / "bomalloc_ffi.dll")
    bins = ["c-api"] if variant in ("once", "hold") else ["bomalloc-compare", "c-api", "retention"]
    cargo(variant, src / "benchmarks", *[s for b in bins for s in ("--bin", b)])
    for name in bins:
        shutil.copy2(release / (name + ".exe"), dst)


if __name__ == "__main__":
    for name in sys.argv[1:] or ["base", "once", "lend", "cap", "tiny"]:
        main(name)
