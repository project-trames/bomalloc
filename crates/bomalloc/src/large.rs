//! Process-only cache for direct allocations. Each bucket has one owner
//! or one cached mapping. Empty slots are the only valid push target.
use crate::{OsSource, SegmentSource};
use std::alloc::Layout;
use std::ptr::{NonNull, null_mut};
use std::sync::atomic::{AtomicPtr, Ordering};

const MIB: usize = 1 << 20;
const SIZES: [usize; 6] = [3 * MIB / 2, 2 * MIB, 3 * MIB, 4 * MIB, 6 * MIB, 8 * MIB];
static SLOTS: [AtomicPtr<u8>; SIZES.len()] = [const { AtomicPtr::new(null_mut()) }; SIZES.len()];

fn bucket(layout: Layout) -> Option<usize> {
    if layout.size() <= MIB || layout.align() > 4096 {
        return None;
    }
    SIZES.iter().position(|&n| n >= layout.size())
}

fn mapping(index: usize) -> Layout {
    // SAFETY: every bucket has a constant size <= 8 MiB and 4 KiB alignment.
    unsafe { Layout::from_size_align_unchecked(SIZES[index], 4096) }
}

fn pop(index: usize) -> Option<NonNull<u8>> {
    NonNull::new(SLOTS[index].swap(null_mut(), Ordering::Acquire))
}

pub(super) fn drain() -> usize {
    let mut bytes = 0;
    for (i, size) in SIZES.iter().enumerate() {
        if let Some(ptr) = pop(i) {
            // SAFETY: the exchange transfers the sole owned mapping.
            unsafe { OsSource.release(ptr, mapping(i)) };
            bytes += size;
        }
    }
    bytes
}

pub(super) fn cached() -> usize {
    SIZES
        .iter()
        .zip(&SLOTS)
        .filter_map(|(&size, slot)| (!slot.load(Ordering::Relaxed).is_null()).then_some(size))
        .sum()
}

pub(super) struct SharedSource;

// SAFETY: every mapping goes directly to OsSource or into one of six
// disjoint classes. A successful publish or pop transfers sole ownership.
// A segment looks like a 2 MiB request but its high alignment bypasses this cache.
unsafe impl SegmentSource for SharedSource {
    const ADVISE: bool = true;
    unsafe fn advise(&self, ptr: NonNull<u8>, length: usize, advice: bomalloc_core::Advice) {
        // SAFETY: segment mappings always bypass the large cache.
        unsafe { OsSource.advise(ptr, length, advice) };
    }

    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        let actual = if let Some(i) = bucket(layout) {
            if let Some(p) = pop(i) {
                return Some(p);
            }
            mapping(i)
        } else {
            layout
        };
        OsSource.acquire(actual).or_else(|| {
            if drain() == 0 {
                None
            } else {
                OsSource.acquire(actual)
            }
        })
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        let actual = if let Some(i) = bucket(layout) {
            if SLOTS[i]
                .compare_exchange(
                    null_mut(),
                    ptr.as_ptr(),
                    Ordering::Release,
                    Ordering::Relaxed,
                )
                .is_ok()
            {
                return;
            }
            mapping(i)
        } else {
            layout
        };
        // SAFETY: we still own the mapping after a failed publish.
        unsafe { OsSource.release(ptr, actual) };
    }
}
