use bomalloc_core::SegmentSource;
use std::alloc::{GlobalAlloc, Layout, System};
use std::ptr::NonNull;

pub struct Host;

// SAFETY: System supports aligned allocations and cross-thread deallocation.
// This example does not install the arena as the process allocator.
unsafe impl SegmentSource for Host {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.size() == 0 {
            return None;
        }
        // SAFETY: layout has nonzero size.
        NonNull::new(unsafe { System.alloc(layout) })
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        // SAFETY: the arena passes the original acquisition exactly once.
        unsafe { System.dealloc(ptr.as_ptr(), layout) }
    }
}
