"""Two C-only variants of the return path. Reuse the original controls."""

import sys
from pathlib import Path
import scope


SECOND = ["base", "pages", "carry", "limit"]


def focus(suite):
    return [
        "hot",
        "mix",
        "pages",
        "query",
        "batch",
        "handoff",
        "resize",
        "saw",
        "large-saw",
        "huge24",
        "rust-only",
        "alternate",
        "ffi-only",
        "shim",
    ] + (["c-mixed", "c-resize", "sqlite"] if suite else [])


def build_extra():
    from compile_scope import prepare, build, locked, WIN

    prepare()
    try:
        for name in ["carry", "limit"]:
            build(name, not WIN)
    finally:
        locked("base")


if __name__ == "__main__":
    if sys.argv[1] == "build":
        build_extra()
    else:
        Path("extra").mkdir(exist_ok=True)
        scope.collect("extra/" + sys.argv[1], SECOND, focus)
