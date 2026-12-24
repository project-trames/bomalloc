#![deny(unsafe_op_in_unsafe_fn, missing_docs)]
//! Hosted allocation with a process-wide arena and thread-local leases.
//!
//! ```
//! use bomalloc::BoGlobalAllocator;
//! #[global_allocator]
//! static GLOBAL: BoGlobalAllocator = BoGlobalAllocator;
//! let v = vec![7_u64; 32];
//! assert_eq!(v[31], 7);
//! ```
//!
//! All instances use the same arena. For explicit limits create an
//! [`Arena`] with [`OsSource`] and keep a [`Local`] per worker instead.

mod os;
pub use bomalloc_core::{Arena, Local, SegmentSource};
pub use os::OsSource;
use std::alloc::{GlobalAlloc, Layout};
use std::cell::RefCell;
use std::ptr::{NonNull, null_mut};

static HEAP: Arena<OsSource> = Arena::new(OsSource, usize::MAX);

thread_local! {
    static CACHE: RefCell<Local<'static, OsSource>> = const { RefCell::new(HEAP.local()) };
}

/// A handle to the shared hosted allocator. Suitable for `#[global_allocator]`.
#[derive(Clone, Copy, Debug, Default)]
pub struct BoGlobalAllocator;

#[inline]
fn with_local<R>(f: impl Fn(&mut Local<'_, OsSource>) -> R) -> R {
    // During TLS destruction and reentrancy, use a temporary lease on the
    // same arena. No recursion guard needs a different pointer domain.
    CACHE
        .try_with(|cell| cell.try_borrow_mut().ok().map(|mut local| f(&mut local)))
        .ok()
        .flatten()
        .unwrap_or_else(|| f(&mut HEAP.local()))
}

impl BoGlobalAllocator {
    /// Release this thread's leases before a long park.
    pub fn flush(&self) {
        with_local(|local| local.flush());
    }

    /// Relinquish this thread's leases and return empty segments to the OS.
    /// Other threads are not stopped. Returns the number of backing bytes released.
    pub fn collect(&self) -> usize {
        self.flush();
        HEAP.collect()
    }

    /// Backing bytes charged by the arena, including retained free space.
    pub fn reserved(&self) -> usize {
        HEAP.reserved()
    }
}

#[inline]
fn raw(block: Option<NonNull<u8>>) -> *mut u8 {
    block.map_or(null_mut(), NonNull::as_ptr)
}

// SAFETY: each request goes to the same static arena. The source maps OS
// pages directly and the local cache is inline. No operation unwinds on OOM.
unsafe impl GlobalAlloc for BoGlobalAllocator {
    #[inline]
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        raw(with_local(|l| l.try_alloc(layout)))
    }

    #[inline]
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        raw(with_local(|l| l.try_alloc_zeroed(layout)))
    }

    #[inline]
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: GlobalAlloc requires the original allocation and layout.
        with_local(|l| unsafe { l.deallocate(NonNull::new_unchecked(ptr), layout) });
    }

    #[inline]
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        // SAFETY: GlobalAlloc transfers the live allocation on success.
        raw(with_local(|l| unsafe {
            l.try_realloc(NonNull::new_unchecked(ptr), layout, size)
        }))
    }
}
