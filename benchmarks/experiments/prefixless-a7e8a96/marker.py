"""Follow-up. Reserve address offset zero in every small slice, never a whole page."""

from variant import edit, splice


def modify(files, slot, ffi):
    # Leave the original base and bitmap length in place. The first live
    # object now has index 1 in both fresh blocks and incoming return bits.
    s = edit(files[slot], "self.bump = base;", "self.bump = unsafe { base.add(class.stride) };")
    files[slot] = edit(s, "self.fresh = capacity as u16;", "self.fresh = (capacity - 1) as u16;")
    f = files[ffi]
    f = splice(
        f,
        "// A raw page-run",
        "    unsafe fn finish(",
        """// Direct requests retain their original alignment at the backing source.
// Land on the next slice boundary, reserving 24 bytes for offset + prefix.
impl Prefix {
    fn direct(self) -> bool {
        self.size.max(1) > (SEGMENT / 2).saturating_sub(self.align)
    }

    fn backing(self) -> Option<(Layout, usize)> {
        let extra = if self.direct() { self.align.max(SLICE + 32) } else { self.align };
        let layout = Layout::from_size_align(self.size.max(1).checked_add(extra)?, self.align).ok()?;
        Some((layout, extra))
    }

""",
    )
    f = edit(
        f,
        "let user = raw.add(offset);",
        """let user = if self.direct() {
                let distance = if self.align >= SLICE {
                    self.align
                } else {
                    32 + (raw.addr() + 32).wrapping_neg() % SLICE
                };
                debug_assert!(distance <= offset && distance >= 24);
                let p = raw.add(distance);
                p.cast::<usize>().sub(3).write(distance);
                p
            } else {
                raw.add(offset)
            };""",
    )
    f = edit(f, "(user.addr() & (SEGMENT-1)) < SLICE", "user.addr() % SLICE == 0")
    f = edit(
        f,
        "let (layout, offset) = Prefix::read(user).backing().unwrap();",
        """let old = Prefix::read(user);
        let (layout, mut offset) = old.backing().unwrap();
        if old.direct() { offset = user.cast::<usize>().sub(3).read(); }""",
    )
    files[ffi] = edit(
        f,
        "if from == to && a.align() == b.align() {",
        "if !old.direct() && !new.direct() && from == to && a.align() == b.align() {",
    )
