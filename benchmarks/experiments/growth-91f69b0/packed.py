"""Keep class and conservative alignment in the same page descriptor."""

from variant import CORE, FFI, HOST, SEGMENT, edit, splice


def pack(files):
    s = files[SEGMENT].replace("atomic::AtomicU8", "atomic::AtomicU16")
    s = edit(s, "AtomicU16::new(u8::MAX)", "AtomicU16::new(255)")
    s = edit(s, "key.store(class.index as u8,", "key.store((4 << 8) | class.index as u16,")
    s = edit(
        s,
        "keys[first].store(key as u8, Ordering::Relaxed);\n            keys[first+1].store(4, Ordering::Relaxed);",
        "keys[first].store((4 << 8) | key as u16, Ordering::Relaxed);",
    )
    s = edit(s, "k.store(u8::MAX,", "k.store(255,")
    s = edit(s, "fn slice_key(p: *mut u8) -> u8", "fn slice_key(p: *mut u8) -> u16")
    s = (
        s[: s.index("    let key = index.map_or(u8::MAX,")]
        + """    let key = index.map_or(255, |k| (4 << 8) | k as u16);
    unsafe { (*base_of(p.as_ptr())).keys[i].store(key, Ordering::Relaxed) };
}

// While this block is live the class is fixed. Raising the exponent is
// monotone for every live object whose start falls on this logical page.
// New leases/runs reset it only after all previous users have returned.
#[doc(hidden)]
#[inline(always)]
pub unsafe fn raise_alignment(p: *mut u8, align: usize) {
    let i = p.addr() % SEGMENT_SIZE / PAGE_SIZE;
    let cell = unsafe { &(*base_of(p)).keys[i] };
    let k = cell.load(Ordering::Relaxed) & 255;
    cell.fetch_max((align.trailing_zeros() as u16) << 8 | k, Ordering::Relaxed);
}
"""
    )
    files[SEGMENT] = s
    files[CORE] = edit(
        files[CORE], "pub use segment::page_hint;", "pub use segment::raise_alignment;"
    )
    h = edit(files[HOST], "fn test_key(p: *mut u8) -> u8", "fn test_key(p: *mut u8) -> u16")
    files[HOST] = splice(
        h,
        "pub unsafe fn page_hint(",
        "pub unsafe fn resize_key(",
        """pub unsafe fn raise_alignment(p: *mut u8, align: usize) {
    unsafe { bomalloc_core::raise_alignment(recover(p).as_ptr(), align) }
}

#[doc(hidden)]
#[inline(always)]
""",
    )
    f = files[FFI]
    f = edit(f, "unsafe fn key(user: *mut c_void) -> u8", "unsafe fn key(user: *mut c_void) -> u16")
    f = edit(f, "return u8::MAX;", "return 255;")
    f = splice(
        f,
        "// One u16 per possible",
        "#[inline(always)]\nfn allocate",
        """#[inline(always)]
unsafe fn describe(user: *mut c_void, tag: u16) -> Prefix {
    if tag as u8 == u8::MAX {
        unsafe { Prefix::read(user) }
    } else {
        Prefix { size: bomalloc::test_stride(tag as u8), align: 1 << (tag >> 8) }
    }
}

""",
    )
    f = splice(
        f,
        "                remember(p, size, align);",
        "                    p.write_bytes(0, count);",
        """                if align > ALIGN {
                    bomalloc::raise_alignment(p, align);
                }
                if zero {
                    let count = bomalloc::test_stride(bomalloc::test_key(p) as u8);
""",
    )
    f = edit(
        f,
        "let k = key(user);\n        let old = describe(user, k);",
        "let tag = key(user);\n        let k = tag as u8;\n        let old = describe(user, tag);",
    )
    f = edit(f, "            remember(user.cast(), size, old.align);\n", "")
    f = edit(f, "let k = key(user);", "let k = key(user) as u8;")
    f = splice(
        f,
        "            if !p.is_null() && old.align > ALIGN",
        "            return p.cast();",
        """            if !p.is_null() && old.align > ALIGN {
                bomalloc::raise_alignment(p, old.align);
            }
""",
    )
    files[FFI] = f.replace("const EXACT: bool = false;\n", "").replace(
        "const SMALL: usize = 4608;\n", ""
    )
