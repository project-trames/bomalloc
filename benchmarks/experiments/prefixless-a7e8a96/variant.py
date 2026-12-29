"""Generate temporary FFI crate variants from the original archived crates."""

import sys
from pathlib import Path

PUBLIC = ["base", "capacity", "exact"]
DIAG = ["prefix", "sized", "pad", "slice", "shift", "wide"]
PREFIX = Path("benchmarks/experiments/prefix")
ARENA = "bomalloc-core/src/arena.rs"
SEGMENT = "bomalloc-core/src/segment.rs"
SLOT = "bomalloc-core/src/slot.rs"
CORE = "bomalloc-core/src/lib.rs"
HOST = "bomalloc/src/lib.rs"
FFI = "bomalloc-ffi/src/lib.rs"


def edit(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


def splice(s, begin, end, replacement):
    start = s.index(begin)
    return s[:start] + replacement + s[s.index(end, start) :]


def template(name):
    return Path(name + ".rs.in").read_text()


def variant(mode):
    if Path(".git").exists() or not (Path("orig") / ARENA).is_file():
        raise RuntimeError("Use a disposable archive with a pristine orig/ copy of crates/")
    assert mode in PUBLIC + ["diag", "marker", "unified", "shared", "trim", "hint"]
    files = {p: (Path("orig") / p).read_text() for p in [ARENA, SEGMENT, CORE, SLOT, HOST, FFI]}
    if mode != "base":
        atomic = "core::sync::atomic::AtomicU8"
        s = edit(
            files[SEGMENT],
            "    leases: AtomicU64,",
            f"    keys: [{atomic}; 64],\n    leases: AtomicU64,",
        )
        s = edit(
            s,
            "            let slots = (&raw mut",
            "            (&raw mut (*p).keys).write("
            f"[const {{ {atomic}::new(u8::MAX) }}; 64]);\n            let slots = (&raw mut",
        )
        s = edit(
            s,
            "                    (*header.slots[idx].state()).start",
            "                    header.keys[idx].store(class.index as u8, Ordering::Relaxed);\n"
            "                    (*header.slots[idx].state()).start",
        )
        s = edit(
            s,
            "                area.map.release_slice(idx);",
            "                header.keys[idx].store(u8::MAX, Ordering::Relaxed);\n"
            "                area.map.release_slice(idx);",
        )
        files[SEGMENT] = s + (PREFIX / "slice.rs.in").read_text()
        files[ARENA] += (PREFIX / "core.rs.in").read_text()
        files[CORE] += """
#[doc(hidden)]
pub use arena::layout_key;
#[doc(hidden)]
pub use segment::slice_key;
#[doc(hidden)]
#[inline(always)]
pub fn test_stride(k: u8) -> usize { class::STRIDES[k as usize] as usize }
"""
        files[HOST] += (PREFIX / "host.rs.in").read_text() + template("bridge")
        if mode == "diag":
            files[FFI] += template("diagnostic")
        else:
            if mode == "exact":
                files[SLOT] = edit(
                    files[SLOT],
                    "let capacity = SLICE_SIZE / class.stride;",
                    "let capacity = 29120 / class.stride;",
                )
            code = template("hybrid").replace("@EXACT@", str(mode == "exact").lower())
            f = splice(files[FFI], "#[derive(Clone, Copy)]", "#[unsafe(no_mangle)]", code + "\n")
            f = splice(
                f,
                "    // SAFETY: a live prefix",
                "/// # Safety",
                """    unsafe {
        let k = key(user);
        if k == u8::MAX { free_other(user); }
        else { bomalloc::test_return(user.cast(), k); }
    }
}

""",
            )
            f = edit(
                f, "unsafe { Prefix::read(user) }.size", "unsafe { describe(user, key(user)).size }"
            )
            f = splice(
                f,
                "    // SAFETY: the prefix and its padding",
                "/// # Safety",
                "    unsafe { resize(user, size) }\n}\n\n",
            )
            files[FFI] = f
    if mode in ("unified", "shared", "trim", "hint"):
        from unified import modify

        modify(files, SLOT, FFI, SEGMENT)
    if mode in ("shared", "trim", "hint"):
        from shared import modify

        modify(files, ARENA, SEGMENT)
    if mode in ("trim", "hint"):
        files[FFI] = edit(
            files[FFI],
            "if k != u8::MAX && size <= bomalloc::test_stride(k) {",
            """// Keep moderate shrinks. For larger reductions try a smaller
        // class, but never discard the inferred alignment guarantee.
        if k != u8::MAX && size <= old.size &&
                (size > old.size / 2 || old.size == old.align) {""",
        )
    if mode == "hint":
        from hint import modify

        modify(files, SEGMENT, CORE, HOST, FFI)
    if mode == "marker":
        from marker import modify

        modify(files, SLOT, FFI)
    for name, body in files.items():
        path = Path("crates") / name
        if path.read_text() != body:
            path.write_bytes(body.encode())


if __name__ == "__main__":
    variant(sys.argv[1])
