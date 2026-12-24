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
pub use bomalloc_core::{
    Advice, Arena, BufferedLocal, CachedSource, Local, PageRun, SegmentSource,
};

pub use os::OsSource;
use std::alloc::{GlobalAlloc, Layout};
use std::cell::RefCell;
use std::ptr::{NonNull, null_mut};

type SharedSource = &'static CachedSource<OsSource, 8>;
static SOURCE: CachedSource<OsSource, 8> = CachedSource::with_idle_limit(OsSource, 2);
static HEAP: Arena<SharedSource> = Arena::new(&SOURCE, usize::MAX);

thread_local! {
    static CACHE: RefCell<BufferedLocal<'static, SharedSource>> = const { RefCell::new(HEAP.local_buffered().with_automatic_collection()) };
}

/// A handle to the shared hosted allocator. Suitable for `#[global_allocator]`.
#[derive(Clone, Copy, Debug, Default)]
pub struct BoGlobalAllocator;

#[cold]
#[inline(never)]
fn temporary<R>(f: impl Fn(&mut BufferedLocal<'_, SharedSource>) -> R) -> R {
    f(&mut HEAP.local_buffered())
}

#[inline(always)]
fn with_local<R>(f: impl Fn(&mut BufferedLocal<'_, SharedSource>) -> R) -> R {
    // During TLS destruction and reentrancy, use a temporary lease on the
    // same arena. No recursion guard needs a different pointer domain.
    CACHE
        .try_with(|cell| cell.try_borrow_mut().ok().map(|mut local| f(&mut local)))
        .ok()
        .flatten()
        .unwrap_or_else(|| temporary(f))
}

impl BoGlobalAllocator {
    /// Enable or disable collection during a long burst of pooled frees
    /// on this thread. Enabled by default. Disabling can reduce release
    /// latency but retains more memory until explicit collection.
    pub fn set_thread_automatic_collection(&self, enabled: bool) {
        with_local(|local| local.set_automatic_collection(enabled));
    }

    /// Prefer segments tagged with this logical domain on the calling
    /// thread. Changing domains flushes local storage. The OS decides
    /// physical placement. This does not bind CPUs or migrate live data.
    pub fn set_thread_locality(&self, locality: Option<u32>) {
        with_local(|local| local.set_locality(locality));
    }

    /// Release this thread's leases before a long park.
    pub fn flush(&self) {
        with_local(|local| local.flush());
    }

    /// Relinquish this thread's leases and return empty segments to the OS.
    /// Other threads are not stopped. Returns the number of backing bytes released.
    pub fn collect(&self) -> usize {
        self.flush();
        HEAP.collect() + SOURCE.collect()
    }

    /// Snapshot of requested OS mapping bytes including cached regions.
    pub fn reserved(&self) -> usize {
        SOURCE.reserved()
    }
}

#[inline]
fn raw(block: Option<NonNull<u8>>) -> *mut u8 {
    block.map_or(null_mut(), NonNull::as_ptr)
}

// A Box or a reference can narrow its pointer's permissions to the old
// object. A return must be able to access the header, the entire size
// class (including padding) and the original OS allocation. Recover the
// provenance exposed by OsSource while this block still pins its mapping.
// Also expose the returning pointer itself so access within a dropping
// Box can use that Box's own permission until its destructor returns.
// SAFETY: ptr names a live allocation of the hosted arena, with no
// remaining access through the old user pointer.
#[inline(always)]
unsafe fn recover(ptr: *mut u8) -> NonNull<u8> {
    unsafe {
        NonNull::new_unchecked(std::ptr::with_exposed_provenance_mut(
            ptr.expose_provenance(),
        ))
    }
}

// SAFETY: each request goes to the same static arena. The source maps OS
// pages directly and the local cache is inline. No operation unwinds on OOM.
unsafe impl GlobalAlloc for BoGlobalAllocator {
    #[inline(always)]
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        raw(with_local(|l| l.try_alloc(layout)))
    }

    #[inline(always)]
    unsafe fn alloc_zeroed(&self, layout: Layout) -> *mut u8 {
        raw(with_local(|l| l.try_alloc_zeroed(layout)))
    }

    #[inline(always)]
    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        // SAFETY: GlobalAlloc requires the original allocation and layout.
        with_local(|l| unsafe { l.deallocate(recover(ptr), layout) });
    }

    #[inline(always)]
    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, size: usize) -> *mut u8 {
        // SAFETY: GlobalAlloc transfers the live allocation on success.
        raw(with_local(|l| unsafe {
            l.try_realloc(recover(ptr), layout, size)
        }))
    }
}
