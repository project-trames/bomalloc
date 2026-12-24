//! Reserve the span without committing the holes. Only the selected
//! 2 MiB intervals can be handed to the arena.
use bomalloc_core::{SEGMENT_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering::Relaxed};

pub const SEGMENTS: usize = 64;
const _: () = assert!(usize::BITS == 64 && SEGMENTS == u64::BITS as usize);

struct Reservation {
    base: NonNull<u8>,
    bytes: usize,
}

impl Reservation {
    fn new(bytes: usize) -> Result<Self, std::io::Error> {
        // SAFETY: one new, inaccessible reservation at an OS-selected
        // address. No memory is read or written before activation.
        #[cfg(unix)]
        let raw = unsafe {
            let ptr = libc::mmap(
                std::ptr::null_mut(),
                bytes,
                libc::PROT_NONE,
                libc::MAP_ANON | libc::MAP_PRIVATE,
                -1,
                0,
            );
            if ptr == libc::MAP_FAILED {
                return Err(std::io::Error::last_os_error());
            }
            if ptr.is_null() {
                libc::munmap(ptr, bytes);
                return Err(std::io::Error::other("null reservation"));
            }
            ptr
        };
        #[cfg(windows)]
        let raw = unsafe {
            use windows_sys::Win32::System::Memory::*;
            VirtualAlloc(std::ptr::null(), bytes, MEM_RESERVE, PAGE_NOACCESS)
        };
        let base = NonNull::new(raw.cast()).ok_or_else(std::io::Error::last_os_error)?;
        Ok(Self { base, bytes })
    }

    fn enable(&self, offset: usize) -> Result<NonNull<u8>, std::io::Error> {
        assert!(offset <= self.bytes - SEGMENT_SIZE);
        // SAFETY: wholly inside the reservation. Construction activates
        // disjoint, aligned ranges before publishing the source.
        let base = unsafe { self.base.add(offset) };
        assert_eq!(base.as_ptr().addr() % SEGMENT_SIZE, 0);
        #[cfg(unix)]
        let ok = unsafe {
            libc::mprotect(
                base.as_ptr().cast(),
                SEGMENT_SIZE,
                libc::PROT_READ | libc::PROT_WRITE,
            ) == 0
        };
        #[cfg(windows)]
        let ok = unsafe {
            use windows_sys::Win32::System::Memory::*;
            VirtualAlloc(
                base.as_ptr().cast(),
                SEGMENT_SIZE,
                MEM_COMMIT,
                PAGE_READWRITE,
            ) == base.as_ptr().cast()
        };
        if !ok {
            return Err(std::io::Error::last_os_error());
        }
        // Fault in the same amount of backing at every spacing.
        for i in (0..SEGMENT_SIZE).step_by(4096) {
            // SAFETY: this reservation owns the enabled range exclusively.
            unsafe { base.as_ptr().add(i).write_volatile(0) };
        }
        Ok(base)
    }
}

impl Drop for Reservation {
    fn drop(&mut self) {
        // SAFETY: the original reservation still owns every range and
        // the arena has relinquished all segments. Also handles early errors.
        #[cfg(unix)]
        unsafe {
            assert_eq!(libc::munmap(self.base.as_ptr().cast(), self.bytes), 0);
        }
        #[cfg(windows)]
        unsafe {
            use windows_sys::Win32::System::Memory::*;
            assert_ne!(VirtualFree(self.base.as_ptr().cast(), 0, MEM_RELEASE), 0);
        }
    }
}

pub struct Space {
    _owner: Reservation,
    slots: [NonNull<u8>; SEGMENTS],
    next: AtomicUsize,
    returned: AtomicU64,
}

// SAFETY: pointers are immutable. Each segment is lent once. Only
// the borrower accesses its contents after construction.
unsafe impl Sync for Space {}

impl Space {
    pub fn new(span: usize) -> Result<Self, std::io::Error> {
        assert!((SEGMENTS * SEGMENT_SIZE..=1usize << 40).contains(&span));
        assert!(span.is_multiple_of(SEGMENT_SIZE));
        let reservation = Reservation::new(span + SEGMENT_SIZE)?;
        let padding = reservation.base.as_ptr().addr().wrapping_neg() % SEGMENT_SIZE;
        let mut slots = [NonNull::dangling(); SEGMENTS];
        let last = span / SEGMENT_SIZE - 1;
        for (i, slot) in slots.iter_mut().enumerate() {
            let offset = padding + i * last / (SEGMENTS - 1) * SEGMENT_SIZE;
            *slot = reservation.enable(offset)?;
        }
        Ok(Self {
            _owner: reservation,
            slots,
            next: AtomicUsize::new(0),
            returned: AtomicU64::new(0),
        })
    }

    pub fn address(&self, index: usize) -> usize {
        self.slots[index].as_ptr().addr()
    }

    pub fn verify(&self) {
        assert_eq!(self.next.load(Relaxed), SEGMENTS);
        assert_eq!(self.returned.load(Relaxed), u64::MAX);
    }
}

// SAFETY: only aligned whole segments are accepted. The source outlives
// all transfers and never reissues an address, even after release.
unsafe impl SegmentSource for &Space {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.size() != SEGMENT_SIZE || layout.align() != SEGMENT_SIZE {
            return None;
        }
        let mut i = self.next.load(Relaxed);
        while let Some(&slot) = self.slots.get(i) {
            match self.next.compare_exchange_weak(i, i + 1, Relaxed, Relaxed) {
                Ok(_) => return Some(slot),
                Err(next) => i = next,
            }
        }
        None
    }

    unsafe fn release(&self, base: NonNull<u8>, layout: Layout) {
        assert_eq!(
            (layout.size(), layout.align()),
            (SEGMENT_SIZE, SEGMENT_SIZE)
        );
        let i = self
            .slots
            .binary_search_by_key(&base.as_ptr().addr(), |p| p.as_ptr().addr())
            .unwrap();
        assert!(i < self.next.load(Relaxed));
        let mask = 1 << i;
        assert_eq!(self.returned.fetch_or(mask, Relaxed) & mask, 0);
    }
}
