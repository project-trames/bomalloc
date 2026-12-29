"""Build four isolated libraries using the preceding experiment's harness."""

import subprocess
import sys
from pathlib import Path

from variant import edit


def create():
    if Path(".git").exists() or not Path("orig/bomalloc-core/src/slot.rs").is_file():
        raise RuntimeError("Use a temporary archive with a clean orig/ copy")
    source = Path("benchmarks/experiments")
    old = source / "growth-91f69b0"
    stress = (source / "prefixless-a7e8a96/stress.c").read_text()
    # Test the exact alternatives using the original independent class calculator.
    stress = edit(
        stress,
        "static void check(",
        """static int valid(size_t cap, size_t n, size_t a) {
    if (a != 16 || n > 256) return cap == expected(n, a);
    if (LANE) return cap == expected(n, 32);
    if (RARE && n <= 176) return cap == expected(n, 16) || cap == expected(n, 32);
    return cap == expected(n, 16);
}

static void check(""",
    )
    stress = edit(stress, "a == 0 && cap == expected(n, a)", "a == 0 && valid(cap, n, a)")
    stress = edit(
        stress,
        "assert(p && bo_malloc_usable_size(p) == cap);",
        "assert(p); cap = bo_malloc_usable_size(p); assert(valid(cap, n, a));",
    )
    stress = edit(
        stress,
        "assert(p && bo_malloc_usable_size(p) == expected(n, 16));",
        "assert(p && valid(bo_malloc_usable_size(p), n, 16));",
    )
    stress = edit(stress, "lengths[i] = expected(n, 16);", "lengths[i] = bo_malloc_usable_size(p);")
    Path("stress.c").write_text(stress)

    paths = (old / "paths.c").read_text()
    # Lane uses the low bit of the 16-byte unit, not a 4 KiB offset.
    paths = edit(
        paths,
        "if (MARKED) assert((uintptr_t)b % 4096 == 16);",
        "if (MARKED) assert((uintptr_t)b % (LANE ? 32 : 4096) == 16);",
    )
    Path("paths.c").write_text(paths)
    make = (old / "make.py").read_text()
    make = edit(
        make,
        "from grow import apply\nfrom matrix import MODES",
        "from lanes import generate as apply\nfrom bench import MODES",
    )
    make = edit(
        make,
        '    compile_c(d, "stress",',
        """    lane = flag + "LANE=" + str(int(m == "lane"))
    rare = flag + "RARE=" + str(int(m == "rare"))
    compile_c(d, "dense")
    compile_c(d, "stress", lane, rare,""",
    )
    make = edit(make, '        "paths",', '        "paths", lane,')
    make = edit(make, 'm in ("once", "combo", "bound", "packed")', 'm != "base"')
    make = edit(make, 'm in ("mark", "combo", "bound", "packed")', 'm != "base"')
    make = edit(make, 'm in ("base", "hint", "bound", "packed") and ', "")
    make = edit(make, '["packed"] if "--packed" in sys.argv else MODES', "MODES")
    Path("make_lanes.py").write_text(make)


if __name__ == "__main__":
    create()
    subprocess.run([sys.executable, "-B", "make_lanes.py", *sys.argv[1:]], check=True)
