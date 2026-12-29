"""Keep the marker a property of the heap, across TLS reuse and fallback."""

import subprocess
import sys
from pathlib import Path

from grow import apply
from variant import ARENA, FFI, SEGMENT, SLOT, edit

EXTRA = ["host", "size"]
OTHER = ["bomalloc/src/host.rs", "bomalloc/Cargo.toml", "bomalloc-ffi/Cargo.toml"]


def generate(mode):
    assert mode in ["base", "bound", *EXTRA]
    # apply() checks for a disposable source tree before any writes.
    apply("base" if mode == "base" else "bound")
    root = Path("crates")
    for name in OTHER:
        (root / name).write_bytes((Path("orig") / name).read_bytes())
    if mode not in EXTRA:
        return

    def change(name, old, new):
        p = root / name
        p.write_bytes(edit(p.read_text(), old, new).encode())

    host, manifest, ffi = OTHER
    change(manifest, "[features]", "[features]\nffi-tags = []")
    change(ffi, "default-features = false }", 'default-features = false, features = ["ffi-tags"] }')
    change(
        host,
        "const ADVISE: bool = true;",
        'const ADVISE: bool = true;\n    const C_MARKER: bool = cfg!(feature = "ffi-tags");',
    )
    change(
        ARENA,
        "pub unsafe trait SegmentSource {",
        """pub unsafe trait SegmentSource {
    // One constant for all allocations sharing this arena, including
    // preexisting Rust returns, reentrant calls and TLS destruction.
    #[doc(hidden)]
    const C_MARKER: bool = false;
""",
    )
    change(ARENA, "lease.receive(class)", "lease.receive::<S>(class)")
    change(ARENA, "NonNull::new(lease.take(class))", "NonNull::new(lease.take::<S>(class))")
    change(ARENA, "let ptr = lease.take(class);", "let ptr = lease.take::<S>(class);")
    for op in ["take", "receive"]:
        change(
            SEGMENT,
            f"pub fn {op}(&mut self, class: Class)",
            f"pub fn {op}<S: SegmentSource>(&mut self, class: Class)",
        )
    change(SEGMENT, "self.take(class)", "self.take::<S>(class)")
    change(SEGMENT, "state()).take(class)", "state()).take(class, S::C_MARKER)")
    change(
        SLOT,
        "pub fn take(&mut self, class: Class)",
        "pub fn take(&mut self, class: Class, tagged: bool)",
    )
    change(
        SLOT,
        "if self.bump.addr() % crate::PAGE_SIZE == 16 {",
        "if tagged && self.bump.addr() % crate::PAGE_SIZE == 16 {",
    )
    if mode == "size":
        # A query never needs the conservative alignment. Realloc still does.
        change(
            FFI,
            "unsafe { describe(user, key(user)).size }",
            """unsafe {
            let k = key(user);
            if k == u8::MAX { Prefix::read(user).size }
            else { bomalloc::test_stride(k) }
        }""",
        )


def build():
    from prepare import create

    create()
    source = Path("make_lanes.py").read_text()
    source = edit(
        source, "from lanes import generate as apply", "from hosted import generate as apply"
    )
    source = edit(source, "from bench import MODES", "from hosted import EXTRA as MODES")
    Path("make_extra.py").write_text(source)
    subprocess.run([sys.executable, "-B", "make_extra.py", *sys.argv[1:]], check=True)


if __name__ == "__main__":
    if len(sys.argv) == 1 or sys.argv[1:] == ["--native"]:
        build()
    else:
        generate(sys.argv[1])
