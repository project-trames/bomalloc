//! Only a C arena writes this table, in unused space at the end of
//! slice zero. Its initialization and assignment sites specialize away
//! for ordinary sources. No field is added to the Rust segment header.
use crate::{PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE, class, segment::Header};
use core::ptr::NonNull;
use core::sync::atomic::{AtomicU8, Ordering::Relaxed};

const PAGES: usize = SEGMENT_SIZE / PAGE_SIZE;
const SLICES: usize = SEGMENT_SIZE / SLICE_SIZE;
const PER_SLICE: usize = SLICE_SIZE / PAGE_SIZE;
const DEFAULT: u8 = class::MIN.trailing_zeros() as u8;

struct Tags {
    keys: [AtomicU8; PAGES],
    align: [AtomicU8; SLICES],
}

const OFFSET: usize = SLICE_SIZE - size_of::<Tags>();
const _: () = assert!(size_of::<Header>() <= OFFSET && align_of::<Tags>() == 1);
const _: () = assert!(class::BINS < u8::MAX as usize);

#[inline(always)]
fn table(p: *mut u8) -> *mut Tags {
    p.map_addr(|a| (a & !(SEGMENT_SIZE - 1)) + OFFSET).cast()
}

#[inline(always)]
fn page(p: *mut u8) -> usize {
    p.addr() % SEGMENT_SIZE / PAGE_SIZE
}

// SAFETY: exclusive fresh segment before publication.
pub(crate) unsafe fn init(base: NonNull<u8>) {
    unsafe {
        table(base.as_ptr()).write(Tags {
            keys: [const { AtomicU8::new(u8::MAX) }; PAGES],
            align: [const { AtomicU8::new(DEFAULT) }; SLICES],
        });
    }
}

// SAFETY: new assignment of an empty slice under the shard guard.
pub(crate) unsafe fn start_slice(p: *mut u8, index: usize) {
    let tags = unsafe { &*table(p) };
    let i = page(p);
    tags.align[i / PER_SLICE].store(DEFAULT, Relaxed);
    for k in &tags.keys[i..i + PER_SLICE] {
        k.store(index as u8, Relaxed);
    }
}

// SAFETY: exclusive assignment of count pages before publishing p.
pub(crate) unsafe fn start_run(p: NonNull<u8>, count: usize, align: usize) {
    let ptr = p.as_ptr();
    let keys = unsafe { &(*table(ptr)).keys };
    let i = page(ptr);
    if align == 1 && (2..=class::MAX_PAGES).contains(&count) {
        keys[i].store(run_key(count), Relaxed);
        keys[i + 1].store(DEFAULT, Relaxed);
    } else {
        // An over-aligned prefixed payload can start on an interior page.
        for k in &keys[i..i + count] {
            k.store(u8::MAX, Relaxed);
        }
    }
}

#[inline(always)]
fn run_key(count: usize) -> u8 {
    (class::CLASSES + count - 2) as u8
}

// SAFETY: both the old and new runs include the first two pages. Retain
// the alignment in the second cell and change only the capacity.
pub(crate) unsafe fn resized(p: NonNull<u8>, count: usize) {
    let ptr = p.as_ptr();
    unsafe { (*table(ptr)).keys[page(ptr)].store(run_key(count), Relaxed) };
}

/// # Safety
/// p belongs to a live pooled C allocation with whole-segment provenance.
/// The live block pins its assignment. Allocation ownership transfer
/// synchronizes the tag writes, independently of the consumer's lease.
#[inline(always)]
pub unsafe fn key(p: *mut u8) -> u8 {
    unsafe { (*table(p)).keys[page(p)].load(Relaxed) }
}

/// # Safety
/// p starts a live unprefixed C allocation with whole-segment provenance.
/// For writes the caller owns it exclusively and the alignment divides
/// the stride. Concurrent small objects share a monotonic upper bound.
#[inline]
pub unsafe fn alignment(p: *mut u8, pages: bool, raise: Option<usize>) -> usize {
    let tags = unsafe { &*table(p) };
    let i = page(p);
    let cell = if pages {
        &tags.keys[i + 1]
    } else {
        &tags.align[i / PER_SLICE]
    };
    if let Some(a) = raise {
        let exp = a.trailing_zeros() as u8;
        if pages {
            cell.store(exp, Relaxed);
        } else {
            cell.fetch_max(exp, Relaxed);
        }
    }
    1usize << cell.load(Relaxed)
}
