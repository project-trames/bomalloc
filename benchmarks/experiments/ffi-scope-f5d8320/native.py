"""Select a packaged C library at run time. Compile the Rust consumer only once."""

import hashlib
import json
import os
import platform
import random
import shutil
import subprocess
import sys
from pathlib import Path

WIN = os.name == "nt"
MAC = platform.system() == "Darwin"
LIB = "bomalloc_ffi.dll" if WIN else "libbomalloc_ffi." + ("dylib" if MAC else "so")
EXE = "consumer.exe" if WIN else "consumer"
MODES = ["base", "pages", "carry", "limit"]
CASES = ["rust-only", "alternate"]


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def schedule():
    rng = random.Random(281202)
    for r in range(12):
        if r % 4 == 0:
            plans = {c: rng.sample(MODES, 4) for c in CASES}
        for c in rng.sample(CASES, 2):
            for i in range(4):
                yield [r + 1, c, i + 1, plans[c][(i + r) % 4]]


def build():
    from compile_scope import prepare, locked
    from variant import edit

    prepare()
    locked("base")

    s = Path("dual.rs.in").read_text()
    s = edit(s, "use bomalloc_ffi as c;", Path("native.rs.in").read_text())
    s = edit(s, "fn validate(separate: bool)", "fn validate(tags: bool)")
    s = edit(
        s,
        "if separate {\n                assert_ne!(p.addr()",
        "if tags {\n                assert_ne!(p.addr()",
    )
    # A packaged shared library has a private heap even in the base mode.
    # Only the prefixless modes also reserve marker addresses.
    s = s.replace("if separate {", "if true {")
    s = edit(s, "    let count = 1 << 20;", "    identify(&args[2]);\n    let count = 1 << 22;")
    s = edit(s, "        c::bo_malloc(n as usize)", "        unsafe { c::bo_malloc(n as usize) }")

    opt = [] if WIN or MAC else ["-C", "link-arg=-Wl,-rpath,$ORIGIN"]
    mf = Path("crates/dual/Cargo.toml")
    try:
        mf.write_text(mf.read_text().split("bomalloc-ffi =")[0])
        Path("crates/dual/src/main.rs").write_text(s)
        locked("base")
        lines = subprocess.check_output(
            [
                "cargo",
                "rustc",
                "--locked",
                "--offline",
                "--release",
                "-p",
                "dual",
                "--message-format=json",
                "--",
                "-L",
                "native=" + str(Path("bin/base").resolve()),
                *opt,
            ],
            text=True,
        )
        artifacts = [
            r for r in map(json.loads, lines.splitlines()) if r["reason"] == "compiler-artifact"
        ]
        assert not any(r["target"]["name"] == "bomalloc_ffi" for r in artifacts)
        rlib = next(
            Path(f)
            for r in artifacts
            if r["target"]["name"] == "bomalloc"
            for f in r["filenames"]
            if f.endswith(".rlib")
        )
        shutil.copy2(next(r["executable"] for r in artifacts if r["target"]["name"] == "dual"), EXE)
        Path("consumer.sha256").write_bytes((digest(rlib) + "\n").encode())
    finally:
        prepare()
        locked("base")


def collect(h):
    info = json.loads((Path("extra") / h / "meta.json").read_text())
    baseline = info["checks"]["base"]["rust_rlib"]["bomalloc"]
    rust = Path("consumer.sha256").read_text().strip()
    assert rust == baseline, (rust, baseline)
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(
            ("LD_", "DYLD_", "MIMALLOC_", "MALLOC_", "Malloc", "JEMALLOC_", "_RJEM_")
        )
    }
    consumer = digest(Path(EXE))

    def run(m, c):
        return list(
            map(
                int,
                subprocess.check_output(
                    [Path("native") / m / EXE, c, m], env=env, timeout=60
                ).split(),
            )
        )

    for m in MODES:
        d = Path("native") / m
        d.mkdir(exist_ok=True, parents=True)
        lib = Path("bin") / m / LIB
        shutil.copy2(EXE, d / EXE)
        shutil.copy2(lib, d / LIB)
        assert digest(d / EXE) == consumer
        assert digest(d / LIB) == info["binaries"][lib.as_posix()]
        assert run(m, "check") == [2 << 20, 2 << 20, 4 << 20]
    data = Path(h) / "native.jsonl"
    with data.open("x", newline="\n") as f:
        for key in schedule():
            _, c, _, m = key
            n, t, v, a, b = run(m, c)
            row = dict(
                key=key, operations=n, elapsed_ns=t, checksum=v, rust=a, ffi=b, reserved=a + b
            )
            print(json.dumps(row, separators=(",", ":")), file=f, flush=True)
    result = dict(sha256=digest(data), consumer=consumer, rust=rust)
    (Path(h) / "native.json").write_bytes((json.dumps(result, indent=2) + "\n").encode())


if __name__ == "__main__":
    if sys.argv[1] == "build":
        build()
    else:
        collect(sys.argv[1])
