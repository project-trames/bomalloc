"""Apply changes only to the disposable source copy. 'orig' is pristine crates/."""

import sys
from pathlib import Path

MODES = ["base", "arith", "split", "both", "tiny"]


def edit(s, old, new):
    assert s.count(old) == 1, old
    return s.replace(old, new)


def update(path, s):
    p = Path("crates") / path
    if p.read_text() != s:
        p.write_bytes(s.encode())


def apply(m):
    if Path(".git").exists() or not Path("orig/bomalloc/src/lib.rs").is_file():
        raise RuntimeError("Use a disposable archive with a pristine orig/ copy of crates/")
    assert m in MODES or m == "resume"
    core, host, ffi = [
        "bomalloc-core/src/arena.rs",
        "bomalloc/src/lib.rs",
        "bomalloc-ffi/src/lib.rs",
    ]
    a, h, f = [(Path("orig") / p).read_text() for p in (core, host, ffi)]
    if m == "resume":
        a += "\n" + Path("resume-core.rs.in").read_text()
        h += "\n" + Path("resume.rs.in").read_text()
        f = edit(
            f,
            "    allocate(size, ALIGN, false)\n",
            """
    let prefix=Prefix{size,align:ALIGN};
    let Some(layout)=prefix.layout() else {return null_mut()};
    unsafe{prefix.finish(bomalloc::resume_alloc(layout))}
""",
        )
        f = edit(
            f,
            "Heap.dealloc(raw, prefix.original_layout());",
            "bomalloc::resume_free(raw,prefix.original_layout());",
        )
    elif m != "base":
        # size is total including the prefix. For align 16, n=1..112 => index 1..7.
        if m == "arith":
            take = "self.alloc_buffered(layout, c_index(layout))"
            put = "unsafe { self.free_buffered(p,layout,c_index(layout)) }; true"
        else:
            take = "let i=c_index(layout)?; self.bins[i].take(STRIDES[i],self.locality,&mut self.budget)"
            put = "c_index(layout).is_some_and(|i|unsafe { self.bins[i].put(p.as_ptr()) })"
        index = "bin(layout)"
        if m in ("arith", "both"):
            index = "if layout.size()<=128 && layout.align()==16 { Some((layout.size()-1)>>4) } else { bin(layout) }"
        if m == "tiny":
            index = "if layout.size()<=128 && layout.align()==16 { Some((layout.size()-1)>>4) } else { None }"
        a += (
            """
#[inline(always)]
fn c_index(layout:Layout)->Option<usize>{ INDEX }
impl<S:SegmentSource> BufferedLocal<'_,S>{
    #[doc(hidden)]
    #[inline(always)]
    pub unsafe fn c_take(&mut self,layout:Layout)->Option<NonNull<u8>>{ TAKE }
    #[doc(hidden)]
    #[inline(always)]
    pub unsafe fn c_put(&mut self,p:NonNull<u8>,layout:Layout)->bool{ PUT }
}
""".replace("INDEX", index)
            .replace("TAKE", take)
            .replace("PUT", put)
        )
        h += """
#[doc(hidden)]
#[inline(always)]
pub unsafe fn c_take(layout:Layout)->Option<NonNull<u8>>{
    try_local(|l|unsafe{l.c_take(layout)}).flatten()
}
#[doc(hidden)]
#[inline(always)]
pub unsafe fn c_put(p:*mut u8,layout:Layout)->bool{
    try_local(|l|unsafe{l.c_put(recover(p),layout)}).unwrap_or(false)
}
"""
        alloc = """
    let prefix=Prefix{size,align:ALIGN};
    let Some(layout)=prefix.layout() else {return null_mut()};
    if let Some(p)=unsafe{bomalloc::c_take(layout)} {return unsafe{prefix.finish(p.as_ptr())};}
    missed_alloc(size)
}
#[inline(never)]
fn missed_alloc(size:usize)->*mut c_void{
    allocate(size, ALIGN, false)
"""
        free = """if !bomalloc::c_put(raw,prefix.original_layout()) {missed_free(raw,prefix.original_layout());}"""
        if m == "tiny":
            alloc = """
    if size.wrapping_sub(1)<112 {
        let layout=unsafe{Layout::from_size_align_unchecked(size+ALIGN,ALIGN)};
        if let Some(p)=unsafe{bomalloc::c_take(layout)} {
            return unsafe{Prefix{size,align:ALIGN}.finish(p.as_ptr())};
        }
    }
    missed_alloc(size)
}
#[inline(never)]
fn missed_alloc(size:usize)->*mut c_void{
    allocate(size, ALIGN, false)
"""
            free = """if prefix.align==ALIGN && prefix.size.wrapping_sub(1)<112 && bomalloc::c_put(raw,prefix.original_layout()){return;}
        missed_free(raw,prefix.original_layout());"""
        if m == "arith":
            # Avoid a second allocation attempt if a completed call reports OOM.
            h = h.replace(
                "->Option<NonNull<u8>>{\n    try_local(|l|unsafe{l.c_take(layout)}).flatten()",
                "->*mut u8{\n    try_local(|l|unsafe{raw(l.c_take(layout))}).unwrap_or_else(||fallback_alloc(layout))",
            )
            alloc = """
    let prefix=Prefix{size,align:ALIGN};
    let Some(layout)=prefix.layout() else {return null_mut()};
    unsafe{prefix.finish(bomalloc::c_take(layout))}
"""
        f = edit(f, "    allocate(size, ALIGN, false)\n", alloc)
        f = edit(f, "Heap.dealloc(raw, prefix.original_layout());", free)
        f += """\n#[inline(never)]
unsafe fn missed_free(raw:*mut u8,layout:Layout){unsafe{Heap.dealloc(raw,layout)}}
"""
    for p, s in [(core, a), (host, h), (ffi, f)]:
        update(p, s)


if __name__ == "__main__":
    apply(sys.argv[1])
