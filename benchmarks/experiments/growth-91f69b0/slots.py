"""Run the full shuffled-return check with the set of admissible physical starts."""

import subprocess
import sys
from pathlib import Path

from grow import apply
from variant import edit


def check(mode):
    test = Path("crates/bomalloc-core/tests/batch.rs")
    apply(mode)
    original = test.read_bytes()
    try:
        body = edit(
            original.decode(),
            "let capacity = SLICE_SIZE / stride;",
            """let offsets: Vec<_> = (0..SLICE_SIZE / stride)
            .map(|i| i * stride)
            .filter(|offset| offset % 4096 != 16)
            .collect();
        let capacity = offsets.len();""",
        )
        body = edit(body, "addr() % SLICE_SIZE, i * stride", "addr() % SLICE_SIZE, offsets[i]")
        test.write_bytes(body.encode())
        subprocess.run(
            [
                "cargo",
                "+nightly-2026-10-16",
                "test",
                "--offline",
                "--locked",
                "-p",
                "bomalloc-core",
                "--test",
                "batch",
            ],
            check=True,
        )
    finally:
        test.write_bytes(original)
        apply("base")


if __name__ == "__main__":
    for name in sys.argv[1:] or ["bound", "packed"]:
        if name not in ("mark", "combo", "bound", "packed"):
            raise ValueError("Requires a variant that skips marked starts")
        check(name)
