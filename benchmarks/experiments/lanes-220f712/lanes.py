"""Reserve a marker only in the C interface. Leave the Rust slot provider intact."""

import shutil
import sys
from pathlib import Path

from grow import apply
from variant import ARENA, FFI, HOST, SLOT, edit, splice, template


def lane(files):
    f = files[FFI]
    # Preserve the caller's alignment in Prefix / slice_align. The 32-byte
    # floor is an internal routing decision, never a stronger C contract.
    f = edit(f, "size.max(1), align) };", "size.max(1), align.max(32)) };")
    f = edit(
        f,
        "from_size_align_unchecked(size, old.align);",
        "from_size_align_unchecked(size, old.align.max(32));",
    )
    f = edit(
        f,
        "if align == ALIGN && n > SEGMENT / 2 - ALIGN {\n            align = 4096;",
        """if align == ALIGN {
            // The prefix consumes 16 bytes. Ordinary prefixed pointers
            // have bit 4 set, every prefixless C pointer has bit 4 clear.
            align = 32;""",
    )
    files[FFI] = edit(f, "user.addr() % 4096 == 16", "user.addr() & 16 != 0")


def rare(files):
    # Check the returned start, not just the bump pointer: a Rust caller
    # may have populated a shared TLS bin with any legal slot in the slice.
    a = files[ARENA]
    a = edit(a, "let q = self.alloc_buffered(new, Some(to))?;", "let q = self.alloc_c(new, to)?;")
    files[ARENA] = a + template("collision")
    files[HOST] = splice(
        files[HOST],
        "pub fn test_alloc(l: Layout)",
        "#[doc(hidden)]",
        """pub fn test_alloc(l: Layout) -> *mut u8 {
    raw(with_local(|local| local.try_c(l)))
}
""",
    )


def generate(mode):
    assert mode in ("base", "bound", "lane", "rare")
    if mode in ("base", "bound"):
        apply(mode)
        return
    apply("bound")
    root = Path("crates")
    shutil.copyfile(Path("orig") / SLOT, root / SLOT)
    files = {k: (root / k).read_text() for k in (ARENA, FFI, HOST)}
    (lane if mode == "lane" else rare)(files)
    for k, body in files.items():
        (root / k).write_bytes(body.encode())
    assert (root / SLOT).read_bytes() == (Path("orig") / SLOT).read_bytes()


if __name__ == "__main__":
    generate(sys.argv[1])
