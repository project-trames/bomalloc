//! Private C heap. Enabling this adapter never changes the Rust instance.
use bomalloc_core::ffi as bins;
use std::alloc::Layout;

type Host = crate::host::Host<true>;
#[path = "heap.rs"]
mod heap;
pub use bins::{ALIGN, LIMIT, PAGE, SEGMENT, SLICE, SMALL, capacity};
pub use heap::BoGlobalAllocator as Heap;
use heap::{raw, recover, with_local};

// SAFETY: the caller has ruled out direct mappings. The live pooled
// allocation pins the segment whose provenance was exposed by OsSource.
#[inline(always)]
pub unsafe fn key(p: *mut u8) -> u8 {
    unsafe { bins::key(recover(p).as_ptr()) }
}

// SAFETY: a live whole-bin allocation. Updates require exclusive access.
#[inline]
pub unsafe fn alignment(p: *mut u8, pages: bool, raise: Option<usize>) -> usize {
    unsafe { bins::alignment(recover(p).as_ptr(), pages, raise) }
}

// SAFETY: p transfers an entire live bin with this key to its C arena.
#[inline(always)]
pub unsafe fn release(p: *mut u8, key: u8) {
    with_local(|l| unsafe { bins::release(l, recover(p), key) })
}

// SAFETY: p owns a run of cap bytes, size stays in the buffered page range.
#[inline(always)]
pub unsafe fn resize_pages(p: *mut u8, cap: usize, size: usize) -> bool {
    with_local(|l| unsafe { bins::resize_pages(l, recover(p), cap, size) })
}

// SAFETY: p exclusively owns the entire indicated bin until success.
#[inline(always)]
pub unsafe fn move_block(p: *mut u8, key: u8, new: Layout) -> *mut u8 {
    raw(with_local(|l| unsafe {
        bins::move_block(l, recover(p), key, new)
    }))
}

#[inline(always)]
pub fn allocate(layout: Layout) -> *mut u8 {
    heap::allocate(layout)
}
