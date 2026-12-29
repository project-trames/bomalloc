"""Run in a throwaway archive with the previous two experiment harnesses."""

import os
import subprocess
import sys
from pathlib import Path

from variant import FFI, edit, template

from hosted import generate as hosted
from lanes import generate as plain


def check(m):
    generate = hosted if m in ("host", "size") else plain
    assert m in ("lane", "rare", "host", "size")
    try:
        generate(m)
        if m in ("host", "size"):
            # Built without bomalloc-ffi, the hosted allocator must also be dense.
            p = Path("crates/bomalloc/src/lib.rs")
            saved = p.read_bytes()
            try:
                with p.open("a") as f:
                    f.write("""
#[test]
fn standalone_heap_is_dense() {
    let l = Layout::from_size_align(16,16).unwrap();
    unsafe {
        let a = BoGlobalAllocator.alloc(l);
        let b = BoGlobalAllocator.alloc(l);
        assert!(!a.is_null() && !b.is_null());
        assert_eq!(b.addr() - a.addr(), 16);
        BoGlobalAllocator.dealloc(a,l);
        BoGlobalAllocator.dealloc(b,l);
        BoGlobalAllocator.collect();
    }
}
""")
                subprocess.run(
                    [
                        "cargo",
                        "test",
                        "--locked",
                        "--offline",
                        "-p",
                        "bomalloc",
                        "--lib",
                        "standalone_heap_is_dense",
                    ],
                    check=True,
                )
            finally:
                p.write_bytes(saved)
        t = template("miri-tests").replace("NEIGHBOR_CAPACITY", "4096")
        if m == "lane":
            t = edit(t, "[(0, 16),", "[(0, 32),")
        t += (
            template("shared")
            .replace("RUST_STEP", "32" if generate is hosted else "16")
            .replace("AFTER_RUST", "16" if generate is hosted else "32")
        )
        with (Path("crates") / FFI).open("a") as f:
            f.write(template("shared-test") + t)
        subprocess.run(
            [
                "cargo",
                "miri",
                "test",
                "--locked",
                "--offline",
                "-p",
                "bomalloc-ffi",
                "--lib",
                "--",
                "--test-threads=1",
            ],
            check=True,
        )
    finally:
        generate("base")


if __name__ == "__main__":
    os.environ["RUSTUP_TOOLCHAIN"] = "nightly-2026-10-16"
    for m in sys.argv[1:] or ["lane", "rare", "host", "size"]:
        print(m, flush=True)
        check(m)
