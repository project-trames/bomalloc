"""Keep a page key current across in-place Rust reallocations."""

from variant import edit


def modify(files, arena, segment):
    files[segment] += """
// SAFETY: this is the start of an exclusively owned resized run.
pub(crate) unsafe fn resized(p: NonNull<u8>, index: Option<usize>) {
    let i = p.addr().get() % SEGMENT_SIZE / PAGE_SIZE;
    let key = index.map_or(u8::MAX, |k| k as u8);
    unsafe { (*base_of(p.as_ptr())).keys[i].store(key, Ordering::Relaxed) };
}
"""
    src = files[arena]
    src = edit(
        src,
        "                if b < a {\n                    // SAFETY: release",
        """                if b < a {
                    unsafe { segment::resized(ptr, to.bin()) };
                    // SAFETY: release""",
    )
    files[arena] = edit(
        src,
        """.try_grow(ptr, a, b, self.locality, &self.arena.source)
                } {
                    return Some(ptr);""",
        """.try_grow(ptr, a, b, self.locality, &self.arena.source)
                } {
                    unsafe { segment::resized(ptr, to.bin()) };
                    return Some(ptr);""",
    )
