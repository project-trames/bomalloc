#![no_std]
#![cfg_attr(target_os = "none", no_main)]
//! A single reusable static grant. No global allocator is needed to serve
//! the requests, including metadata and the return path.
use bomalloc_core::{Arena, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use core::alloc::Layout;
use core::cell::UnsafeCell;
use core::mem::MaybeUninit;
use core::ptr::NonNull;
use core::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

struct Grant {
    busy: AtomicBool,
    returns: AtomicUsize,
    // Allow arbitrary linker alignment, even on hosted targets.
    storage: UnsafeCell<[MaybeUninit<u8>; 2 * SEGMENT_SIZE - 1]>,
}

// SAFETY: only a successful claimant accesses storage. Release completes
// all writes before another acquire can claim this address.
unsafe impl Sync for Grant {}

impl Grant {
    fn base(&self) -> NonNull<u8> {
        let start = self.storage.get().cast::<u8>();
        let skip = start.addr().wrapping_neg() & (SEGMENT_SIZE - 1);
        // SAFETY: skip < SEGMENT_SIZE leaves a full segment in storage.
        unsafe { NonNull::new_unchecked(start.add(skip)) }
    }
}

// SAFETY: single stable aligned grant with exclusive claim and exact return.
unsafe impl SegmentSource for &Grant {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.size() != SEGMENT_SIZE || layout.align() != SEGMENT_SIZE {
            return None;
        }
        self.busy
            .compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed)
            .ok()?;
        Some(self.base())
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        assert_eq!(ptr, self.base());
        assert_eq!(layout.size(), SEGMENT_SIZE);
        // SAFETY: the arena has completely relinquished the grant.
        // Simulate a backend that destroys the header before reuse.
        unsafe { ptr.as_ptr().write_bytes(0xa5, SLICE_SIZE) };
        self.returns.fetch_add(1, Ordering::Relaxed);
        assert!(self.busy.swap(false, Ordering::Release));
    }
}

static GRANT: Grant = Grant {
    busy: AtomicBool::new(false),
    returns: AtomicUsize::new(0),
    storage: UnsafeCell::new([MaybeUninit::uninit(); 2 * SEGMENT_SIZE - 1]),
};

#[cfg_attr(test, test)]
fn static_grant_can_be_recycled_between_arenas_and_retyped() {
    let first = Arena::new(&GRANT, SEGMENT_SIZE);
    let second = Arena::new(&GRANT, SEGMENT_SIZE);
    let mut previous = None;
    let runs = if cfg!(miri) { 4 } else { 256 };
    for round in 0..runs {
        let (current, other) = if round % 2 == 0 {
            (&first, &second)
        } else {
            (&second, &first)
        };
        let mut owner = current.local();
        let small = Layout::from_size_align([16, 192, 4096, 768][round % 4], 16).unwrap();
        let run = Layout::from_size_align(300_000, 16_384).unwrap();
        let a = owner.try_alloc(small).unwrap();
        let b = owner.try_alloc(run).unwrap();
        if let Some(address) = previous {
            assert_eq!(a.as_ptr().addr(), address);
        }
        previous = Some(a.as_ptr().addr());
        assert!(other.try_alloc(small).is_none());
        assert_eq!(other.reserved(), 0);
        // SAFETY: both allocations are live, disjoint and owned here.
        unsafe {
            a.as_ptr().write(17);
            b.as_ptr().write(23);
            current.deallocate(b, run);
        }
        owner.flush();
        let mut pages = current.try_zeroed_pages(2, 2).unwrap();
        let tail = pages.split_off(1).unwrap();
        assert_eq!(tail[0], 0);
        pages[0] = 0x51;
        drop(tail);
        assert_eq!(pages[0], 0x51);
        drop(pages);
        assert_eq!(current.collect(), 0);
        unsafe {
            assert_eq!(a.as_ptr().read(), 17);
            current.deallocate(a, small);
        }
        assert_eq!(current.collect(), SEGMENT_SIZE);
        assert_eq!(current.reserved(), 0);
        assert_eq!(GRANT.returns.load(Ordering::Relaxed), round + 1);
    }
}

// Link-only smoke image. No operating system, bootstrap allocator, or
// hardware-specific boot protocol is provided. Native tests run the same
// exercise under the platform's test harness.
#[cfg(target_os = "none")]
#[unsafe(no_mangle)]
pub extern "C" fn _start() -> ! {
    static_grant_can_be_recycled_between_arenas_and_retyped();
    halt()
}

#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    halt()
}

#[cfg(target_os = "none")]
fn halt() -> ! {
    loop {
        core::hint::spin_loop();
    }
}
