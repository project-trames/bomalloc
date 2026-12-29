import subprocess, shutil
from pathlib import Path


def call(cmd):
    subprocess.run(cmd.split(), check=True)


b = Path("bin")
for d in ("old", "abort", "unwind"):
    (b / d).mkdir(parents=True, exist_ok=True)
t = Path("target/x86_64-pc-windows-gnu/release")
six = "benchmarks" / t
rust = "benchmarks/rust-peers" / t
for p in [
    *six.glob("app-*.exe"),
    six / "bomalloc-compare.exe",
    six / "c-api.exe",
    rust / "rust-peers.exe",
    rust / "app-ferroc.exe",
    rust / "app-talc.exe",
]:
    shutil.copy(p, b)
base = "cargo build --release --locked --manifest-path benchmarks/Cargo.toml "
call(base + "--features lab --bin address-span")
shutil.copy(six / "address-span.exe", b)
for a in ("unwind", "abort"):
    call(
        "cargo build-ffi --locked"
        if a == "abort"
        else "cargo build --locked --release -p bomalloc-ffi"
    )
    shutil.copy(t / "bomalloc_ffi.dll", b / a)
    call(
        f"gcc -std=c11 -O3 -Iinclude client.c {t}/libbomalloc_ffi.dll.a -o bin/{a}/client.exe"
    )
    call(f"bin/{a}/client.exe 16")
s = Path("crates/bomalloc-core/src")
orig = {s / f: (s / f).read_bytes() for f in ["segment.rs", "arena.rs"]}
try:
    shutil.copy("old.rs", s / "segment.rs")
    shutil.copy("old-arena.rs", s / "arena.rs")
    call(base + "--features extended --bin bomalloc-compare --bin c-api")
    for p in ("bomalloc-compare.exe", "c-api.exe"):
        shutil.copy(six / p, b / "old")
finally:
    for p, data in orig.items():
        p.write_bytes(data)
(b / "compiler").write_bytes(
    subprocess.check_output(["rustc", "-Vv"]) + b"target: x86_64-pc-windows-gnu\n"
)
