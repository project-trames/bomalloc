//! Linux-only counterfactual. These large requests go directly through
//! the core arena to its source. No change to any installed allocator.
use bomalloc::{Arena, OsSource, SegmentSource};
use serde_json::Value;
use std::alloc::{GlobalAlloc, Layout};
use std::ptr::NonNull;

struct Unreserved;

// SAFETY: accept only the experiment's whole, anonymous direct requests.
// mmap provides at least 16-byte alignment on supported Linux hosts.
unsafe impl SegmentSource for Unreserved {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.align() != 16 || layout.size() < 64 * super::MIB {
            return None;
        }
        let raw = unsafe {
            libc::mmap(
                std::ptr::null_mut(),
                layout.size(),
                libc::PROT_READ | libc::PROT_WRITE,
                libc::MAP_ANONYMOUS | libc::MAP_PRIVATE | libc::MAP_NORESERVE,
                -1,
                0,
            )
        };
        if raw == libc::MAP_FAILED {
            return None;
        }
        if raw.is_null() {
            unsafe { libc::munmap(raw, layout.size()) };
            return None;
        }
        NonNull::new(raw.cast())
    }

    unsafe fn release(&self, base: NonNull<u8>, layout: Layout) {
        // SAFETY: release the original whole mapping at most once.
        unsafe { libc::munmap(base.as_ptr().cast(), layout.size()) };
    }
}

struct Direct<S: SegmentSource>(Arena<S>);

// SAFETY: used only by the private, single-block experiment. The original
// returned pointer is passed back without narrowing its provenance.
unsafe impl<S: SegmentSource> GlobalAlloc for Direct<S> {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        self.0
            .try_alloc(layout)
            .map_or(std::ptr::null_mut(), NonNull::as_ptr)
    }

    unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
        unsafe { self.0.deallocate(NonNull::new_unchecked(p), layout) }
    }
}

fn trial(source: impl SegmentSource, bytes: usize) -> Value {
    let a = Direct(Arena::new(source, bytes));
    let row = super::wide(&a, bytes);
    assert_eq!(a.0.reserved(), 0);
    row
}

pub fn measure(name: &str, mib: usize) -> Value {
    assert!((64..=65536).contains(&mib));
    match name {
        "ordinary" => trial(OsSource, mib * super::MIB),
        "noreserve" => trial(Unreserved, mib * super::MIB),
        _ => panic!("unknown mapping policy"),
    }
}
