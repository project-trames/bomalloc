"""Use a single page-granularity class table for every cached layout."""

from variant import edit, splice


def modify(files, slot, ffi, segment):
    # Reserve the very last possible start (+32752) for a normal direct
    # mapping. A whole stride fits there only in the 16-byte class.
    files[slot] = edit(
        files[slot],
        "let capacity = SLICE_SIZE / class.stride;",
        "let capacity = SLICE_SIZE / class.stride - usize::from(class.stride == 16);",
    )
    s = files[segment]
    s = edit(s, "AtomicU8; 64]", "AtomicU8; 512]")
    s = edit(s, "new(u8::MAX) }; 64]", "new(u8::MAX) }; 512]")
    s = edit(
        s,
        "header.keys[idx].store(class.index as u8, Ordering::Relaxed);",
        """for key in &header.keys[idx * 8 .. idx * 8 + 8] {
                        key.store(class.index as u8, Ordering::Relaxed);
                    }""",
    )
    s = edit(s, "                header.keys[idx].store(u8::MAX, Ordering::Relaxed);\n", "")
    s = edit(
        s,
        "let i = p.addr() % SEGMENT_SIZE / SLICE_SIZE;",
        "let i = p.addr() % SEGMENT_SIZE / PAGE_SIZE;",
    )
    s = edit(
        s,
        "        // SAFETY: this reservation pins a disjoint range until returned.",
        """        // Initialize each new assignment before publishing the live run.
        let keys = unsafe { &self.base.as_ref().keys };
        if align == 1 && (2..=32).contains(&count) {
            let key = crate::class::CLASSES + count - 2;
            keys[first].store(key as u8, Ordering::Relaxed);
        } else {
            // A prefixed payload may start on an interior page of its run.
            for k in &keys[first..first+count] {
                k.store(u8::MAX, Ordering::Relaxed);
            }
        }
        // SAFETY: this reservation pins a disjoint range until returned.""",
    )
    files[segment] = s
    f = files[ffi]
    f = edit(
        f, "align <= 4096 && size <= SMALL / align * align", "align <= 4096 && size <= 32 * 4096"
    )
    f = edit(
        f,
        "align: 1usize << stride.trailing_zeros()",
        "align: (1usize << stride.trailing_zeros()).min(4096)",
    )
    f = edit(
        f,
        "impl Prefix {",
        """impl Prefix {
    fn normal_direct(self) -> bool {
        self.align == ALIGN && self.size > SEGMENT / 2 - ALIGN
    }
""",
    )
    f = edit(
        f,
        "if n.checked_add(align)? > SEGMENT / 2 {",
        """if self.normal_direct() {
            offset = SLICE + 32;
        } else if n.checked_add(align)? > SEGMENT / 2 {""",
    )
    f = edit(
        f,
        "let user = raw.add(offset);",
        """let user = if self.normal_direct() {
                let distance = 32 + (raw.addr() + 48).wrapping_neg() % SLICE;
                debug_assert!(distance <= offset && distance >= 24);
                let p = raw.add(distance);
                p.cast::<usize>().sub(3).write(distance);
                p
            } else {
                raw.add(offset)
            };""",
    )
    f = edit(
        f,
        "(user.addr() & (SEGMENT-1)) < SLICE",
        "(user.addr() & (SEGMENT-1)) < SLICE || user.addr() % SLICE == SLICE - 16",
    )
    f = edit(
        f,
        "let (layout, offset) = Prefix::read(user).backing().unwrap();",
        """let old = Prefix::read(user);
        let (layout, mut offset) = old.backing().unwrap();
        if old.normal_direct() { offset = user.cast::<usize>().sub(3).read(); }""",
    )
    f = edit(
        f,
        "if from == to && a.align() == b.align() {",
        "if !old.normal_direct() && !new.normal_direct() && from == to && a.align() == b.align() {",
    )
    files[ffi] = splice(
        f,
        "// Only pooled pointers can reach this load.",
        "    unsafe { bomalloc::test_key",
        "// Every other live user pointer is in pooled storage.\n",
    )
