//! Private interface between the C adapter and the arena. No lookup on
//! ordinary Rust allocation, release, or resize.
use super::{BufferedLocal, Layout, NonNull, STRIDES, SegmentSource, bin};
use crate::{PAGE_SIZE, class, tags};

pub use crate::{PAGE_SIZE as PAGE, SEGMENT_SIZE as SEGMENT, SLICE_SIZE as SLICE};
pub use tags::{alignment, key};

pub const ALIGN: usize = class::MIN;
pub const SMALL: usize = class::MAX_SMALL;
pub const LIMIT: usize = class::MAX_PAGES * PAGE_SIZE;

#[inline(always)]
pub fn capacity(key: u8) -> usize {
    STRIDES[key as usize] as usize
}

// SAFETY: exclusive whole-bin allocation with this key in the same C arena.
#[inline(always)]
pub unsafe fn release<S: SegmentSource>(local: &mut BufferedLocal<'_, S>, p: NonNull<u8>, key: u8) {
    let index = key as usize;
    if !unsafe { local.bins[index].put(p.as_ptr()) } {
        // A full bin returns the entire stride. Its index determines the
        // small class and the stride determines the exact page count.
        let layout = Layout::from_size_align(capacity(key), ALIGN).unwrap();
        unsafe { local.return_full(p, layout, index) };
    }
}

// SAFETY: p owns a live run of capacity bytes. Both sizes are in the
// buffered page range. A failed extension leaves the assignment intact.
#[inline]
pub unsafe fn resize_pages<S: SegmentSource>(
    local: &mut BufferedLocal<'_, S>,
    p: NonNull<u8>,
    capacity: usize,
    size: usize,
) -> bool {
    let pages = size.div_ceil(PAGE_SIZE);
    if !unsafe { local.resize_pages(p, capacity / PAGE_SIZE, pages) } {
        return false;
    }
    unsafe { tags::resized(p, pages) };
    true
}

// SAFETY: p owns an entire live bin of this key. The alignment of new
// preserves the original guarantee. Failure leaves p untouched.
#[inline]
pub unsafe fn move_block<S: SegmentSource>(
    local: &mut BufferedLocal<'_, S>,
    p: NonNull<u8>,
    key: u8,
    new: Layout,
) -> Option<NonNull<u8>> {
    let to = bin(new)?;
    if to == key as usize {
        return Some(p);
    }
    let q = local.alloc_buffered(new, Some(to))?;
    unsafe {
        p.as_ptr()
            .copy_to_nonoverlapping(q.as_ptr(), capacity(key).min(new.size()));
        release(local, p, key);
    }
    Some(q)
}
