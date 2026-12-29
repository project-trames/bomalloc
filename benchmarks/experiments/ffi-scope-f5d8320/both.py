"""Check the actual Rust global allocator and SQLite together in one process."""

from pathlib import Path
import json
import subprocess
import shutil
from compile_scope import locked, prepare
from isolate import check_rust
from scope import sha


def test():
    prepare()
    results = {}
    src = Path("benchmarks/src/bin/both.rs")
    assert not src.exists()
    shutil.copyfile("both.rs.in", src)
    try:
        for m in ["base", "pages"]:
            locked(m)
            subprocess.run(
                [
                    "cargo",
                    "build",
                    "--locked",
                    "--offline",
                    "--release",
                    "--manifest-path",
                    "benchmarks/Cargo.toml",
                    "--bin",
                    "both",
                ],
                check=True,
            )
            binary = Path("benchmarks/target/release/both")
            vals = [int(x) for x in subprocess.check_output([binary, m]).split()]
            results[m] = dict(
                sha=sha(binary),
                rows=vals[0],
                bytes=vals[1],
                before=vals[2:4],
                both=vals[4:6],
                closed=vals[6:8],
                end=vals[8:10],
            )
            check_rust()
        assert results["base"]["bytes"] == results["pages"]["bytes"]
        print(json.dumps(results, indent=2))
    finally:
        src.unlink()
        locked("base")


if __name__ == "__main__":
    test()
