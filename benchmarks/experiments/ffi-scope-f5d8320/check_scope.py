"""Run only in a standalone archive with miri and rust-src installed."""

import subprocess
import sys
from pathlib import Path
from compile_scope import prepare, locked
from isolate import check_rust, MODES, EXTRA
from variant import FFI, template


def run(mode):
    if mode not in MODES[1:] + EXTRA:
        raise ValueError(mode)
    locked(mode)
    private = Path("crates/bo-private-host/src/lib.rs")
    prev = private.read_bytes()
    try:
        with private.open("a") as f:
            f.write("""
#[doc(hidden)]
pub fn test_busy<T>(f: impl FnOnce()->T) ->T {
    cache::with(|cell| {
        let _guard=cell.borrow_mut();
        f()
    }).unwrap()
}
""")
        with (Path("crates") / FFI).open("a") as f:
            f.write(template("miri-tests").replace("NEIGHBOR_CAPACITY", "4096"))
            f.write(template("scope-tests"))
        print("Testing", mode, flush=True)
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
        private.write_bytes(prev)
        locked("base")
        check_rust()


if __name__ == "__main__":
    prepare()
    for mode in sys.argv[1:] or MODES[1:] + EXTRA:
        run(mode)
