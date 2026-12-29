"""A live cached page run has at least two pages. Reuse its second key byte."""

from variant import edit


def modify(files, segment, core, host, ffi):
    s = edit(
        files[segment],
        "keys[first].store(key as u8, Ordering::Relaxed);",
        """keys[first].store(key as u8, Ordering::Relaxed);
            keys[first+1].store(4, Ordering::Relaxed);""",
    )
    s = edit(
        s,
        "unsafe { (*base_of(p.as_ptr())).keys[i].store(key, Ordering::Relaxed) };",
        """unsafe {
        let keys = &(*base_of(p.as_ptr())).keys;
        keys[i].store(key, Ordering::Relaxed);
        if index.is_some() {
            keys[i+1].store(4, Ordering::Relaxed);
        }
    }""",
    )
    files[segment] = (
        s
        + """
// With a live 2..32 page run no other allocation starts on its second page.
// Four means the ordinary alignment. On TLS reuse a cached stronger value
// can over-align the next ordinary resize, never weaken a promised alignment.
#[doc(hidden)]
#[inline(always)]
pub unsafe fn page_hint(p: *mut u8, write: Option<u8>) -> u8 {
    let i = p.addr() % SEGMENT_SIZE / PAGE_SIZE;
    let cell = unsafe { &(*base_of(p)).keys[i + 1] };
    if let Some(value) = write {
        cell.store(value, Ordering::Relaxed);
        value
    } else {
        cell.load(Ordering::Relaxed)
    }
}
"""
    )
    files[core] += "\n#[doc(hidden)]\npub use segment::page_hint;\n"
    files[host] += """
#[doc(hidden)]
#[inline(always)]
pub unsafe fn page_hint(p: *mut u8, write: Option<u8>) -> u8 {
    unsafe { bomalloc_core::page_hint(recover(p).as_ptr(), write) }
}
"""
    f = edit(
        files[ffi],
        "align: (1usize << stride.trailing_zeros()).min(4096)",
        """align: if stride > SMALL {
            1usize << unsafe { bomalloc::page_hint(user.cast(), None) }
        } else {
            1usize << stride.trailing_zeros()
        }""",
    )
    files[ffi] = edit(
        f,
        "remember(p, size, align);",
        """remember(p, size, align);
                if align > ALIGN && size > SMALL / align * align {
                    bomalloc::page_hint(p, Some(align.trailing_zeros() as u8));
                }""",
    )
