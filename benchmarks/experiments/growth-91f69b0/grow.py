"""Temporary changes over the previous hint prototype, never over the working tree."""

from pathlib import Path

from variant import (
    ARENA,
    CORE,
    FFI,
    HOST,
    SEGMENT,
    SLOT,
    edit,
    splice,
    template,
    variant,
)

from matrix import MODES


def marker(files):
    s = files[SLOT]
    s = edit(
        s,
        "SLICE_SIZE / class.stride - usize::from(class.stride == 16)",
        "SLICE_SIZE / class.stride",
    )
    files[SLOT] = edit(
        s,
        "            let block = self.bump;",
        """            // A 4 KiB-aligned raw allocation plus 16 B is a prefixed
            // payload. Never issue that start. Keep physical bitmap indices:
            // skipped starts never become live or produce a return bit.
            if self.bump.addr() % crate::PAGE_SIZE == 16 {
                self.fresh -= 1;
                self.bump = unsafe { self.bump.add(class.stride) };
                if self.fresh == 0 { return null_mut(); }
            }
            let block = self.bump;""",
    )
    f = files[FFI]
    f = splice(f, "    fn normal_direct(", "    fn backing(", "")
    f = edit(
        f,
        "if self.normal_direct() {\n            offset = SLICE + 32;",
        """if align == ALIGN && n > SEGMENT / 2 - ALIGN {
            align = 4096;""",
    )
    f = splice(
        f,
        "            let user = if self.normal_direct()",
        "            user.cast::<Self>()",
        "            let user = raw.add(offset);\n",
    )
    f = edit(f, "user.addr() % SLICE == SLICE - 16", "user.addr() % 4096 == 16")
    f = splice(
        f,
        "        let (layout, mut offset) = old.backing()",
        "        Heap.dealloc(",
        "        let (layout, offset) = old.backing().unwrap();\n",
    )
    files[FFI] = edit(f, "!old.normal_direct() && !new.normal_direct() && from == to", "from == to")


def resize(files):
    a = files[ARENA]
    a = splice(
        a,
        "            (Route::Pages { count: a,",
        "            _ => {}",
        """            (Route::Pages { count: a, .. }, Route::Pages { count: b, .. }) => {
                if unsafe { self.resize_pages(ptr, a, b, to.bin()) } {
                    return Some(ptr);
                }
            }
""",
    )
    anchor = "    /// Resize with the original alignment."
    files[ARENA] = edit(a, anchor, template("resize-pages") + "\n" + anchor) + template("resize-key")
    files[HOST] += template("resize-host")
    f = files[FFI]
    anchor = "        if k == u8::MAX && !small(size, old.align) {"
    files[FFI] = edit(
        f,
        anchor,
        """        if k != u8::MAX && small(size, old.align) {
            let l = Layout::from_size_align_unchecked(size, old.align);
            let p = bomalloc::resize_key(user.cast(), k, l);
            if !p.is_null() && old.align > ALIGN && size > SMALL / old.align * old.align {
                bomalloc::page_hint(p, Some(old.align.trailing_zeros() as u8));
            }
            return p.cast();
        }
"""
        + anchor,
    )


def bounded_alignment(files):
    # Every alignment ever requested in this live slice divides its stride.
    # Only explicit stronger requests and resize transfers raise the bound.
    s = files[SEGMENT]
    t = "core::sync::atomic::AtomicU8"
    s = edit(s, "    leases: AtomicU64,", f"    aligns: [{t}; 64],\n    leases: AtomicU64,")
    s = edit(
        s,
        "            (&raw mut (*p).keys)",
        f"            (&raw mut (*p).aligns).write([const {{ {t}::new(4) }}; 64]);\n            (&raw mut (*p).keys)",
    )
    s = edit(
        s,
        "                    for key in &header.keys",
        """                    header.aligns[idx].store(4, Ordering::Relaxed);
                    for key in &header.keys""",
    )
    files[SEGMENT] = (
        s
        + """
#[doc(hidden)]
#[inline(always)]
pub unsafe fn slice_align(p: *mut u8, raise: Option<u8>) -> u8 {
    let i = p.addr() % SEGMENT_SIZE / SLICE_SIZE;
    let cell = unsafe { &(*base_of(p)).aligns[i] };
    if let Some(exp) = raise { cell.fetch_max(exp, Ordering::Relaxed); }
    cell.load(Ordering::Relaxed)
}
"""
    )
    files[CORE] += "\n#[doc(hidden)]\npub use segment::slice_align;\n"
    files[HOST] += """
#[doc(hidden)]
#[inline(always)]
pub unsafe fn slice_align(p: *mut u8, raise: Option<u8>) -> u8 {
    unsafe { bomalloc_core::slice_align(recover(p).as_ptr(), raise) }
}
"""
    f = edit(
        files[FFI],
        "1usize << stride.trailing_zeros()",
        "1usize << unsafe { bomalloc::slice_align(user.cast(), None) }",
    )
    for a, guard in [("align", ""), ("old.align", "!p.is_null() && ")]:
        anchor = f"if {guard}{a} > ALIGN && size > SMALL / {a} * {a} {{"
        f = edit(
            f,
            anchor,
            f"""if {guard}{a} > ALIGN && size <= SMALL / {a} * {a} {{
                bomalloc::slice_align(p, Some({a}.trailing_zeros() as u8));
            }} else {anchor}""",
        )
    files[FFI] = f


def apply(mode):
    assert mode in MODES + ["packed"]
    variant("base" if mode == "base" else "hint")
    if mode in ["base", "hint"]:
        return
    files = {k: (Path("crates") / k).read_text() for k in (ARENA, SEGMENT, SLOT, CORE, HOST, FFI)}
    if mode in ("mark", "combo", "bound", "packed"):
        marker(files)
    if mode in ("once", "combo", "bound", "packed"):
        resize(files)
    if mode == "bound":
        bounded_alignment(files)
    if mode == "packed":
        from packed import pack

        pack(files)
    for name, body in files.items():
        (Path("crates") / name).write_bytes(body.encode())


if __name__ == "__main__":
    import sys

    apply(sys.argv[1])
