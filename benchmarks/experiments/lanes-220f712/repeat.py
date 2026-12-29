"""Reuse the base and bound binaries for the two heap-specific variants."""

import sys
from pathlib import Path

import bench

if __name__ == "__main__":
    Path("repeat").mkdir(exist_ok=True)
    bench.collect("repeat/" + sys.argv[1], bench.SECOND)
