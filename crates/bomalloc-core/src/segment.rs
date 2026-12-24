//! The directory visitor controls unused territory. A lease controls an
//! active slice independently, so transferring territory never moves objects.
use core::cell::UnsafeCell;
use core::ptr::NonNull;
use core::sync::atomic::{AtomicPtr, AtomicU64, Ordering};

use crate::class::Class;
use crate::pages::{Map, Returns};
use crate::slot::Slot;
use crate::{PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE};

pub(crate) struct Header {
    pub next: AtomicPtr<Header>,
    leases: AtomicU64,
    pages: Returns,
    territory: UnsafeCell<Territory>,
    slots: [Slot; 64],
}

struct Territory {
    map: Map,
    slabs: u64,
}

const _: () = assert!(size_of::<Header>() <= SLICE_SIZE);

pub(crate) struct Lease {
    header: NonNull<Header>,
    index: usize,
}

impl Lease {
    #[inline]
    fn slot(&self) -> &Slot {
        // SAFETY: our lease pins the segment until drop.
        unsafe { &self.header.as_ref().slots[self.index] }
    }

    #[inline]
    pub fn take(&mut self, class: Class) -> *mut u8 {
        let slot = self.slot();
        // SAFETY: this lease is the unique consumer. No mutable reference to
        // state survives across drain.
        unsafe {
            let block = (*slot.state()).take(class);
            if !block.is_null() {
                return block;
            }
            slot.drain();
            (*slot.state()).take(class)
        }
    }

    // SAFETY: block is an outstanding small allocation in this arena.
    #[inline]
    pub unsafe fn try_put(&mut self, block: *mut u8) -> bool {
        if base_of(block) != self.header.as_ptr() || slice_of(block) != self.index {
            return false;
        }
        // SAFETY: identity establishes exclusive access via our lease.
        unsafe { (*self.slot().state()).put(block) };
        true
    }
}

impl Drop for Lease {
    fn drop(&mut self) {
        // SAFETY: release all consumer writes and never touch the header
        // again. Other leases may change concurrently, hence an RMW.
        unsafe { &(*self.header.as_ptr()).leases }.fetch_and(!(1 << self.index), Ordering::Release);
    }
}

#[inline]
fn base_of(block: *mut u8) -> *mut Header {
    block.map_addr(|addr| addr & !(SEGMENT_SIZE - 1)).cast()
}

#[inline]
fn slice_of(block: *mut u8) -> usize {
    (block.addr() % SEGMENT_SIZE) / SLICE_SIZE
}

// SAFETY: block is a live, exclusively owned small allocation.
pub(crate) unsafe fn return_small(block: *mut u8) {
    // SAFETY: direct allocations never enter this path.
    unsafe {
        let slot = &raw const (*base_of(block)).slots[slice_of(block)];
        Slot::publish(slot, block);
    }
}

// SAFETY: block and count describe exactly one live page run.
pub(crate) unsafe fn return_pages(block: *mut u8, count: usize) {
    let page = block.addr() % SEGMENT_SIZE / PAGE_SIZE;
    // SAFETY: all unpublished pages still pin the segment.
    unsafe { &(*base_of(block)).pages }.publish(page, count);
}

/// A unique visitor to the territory, created before publication or under
/// the shard guard. The raw base retains provenance over the entire segment.
pub(crate) struct Visit {
    base: NonNull<Header>,
}

impl Visit {
    // SAFETY: raw is a fresh allocation of SEGMENT_LAYOUT.
    pub unsafe fn init(raw: NonNull<u8>) -> Self {
        let base = raw.cast::<Header>();
        // Build the slot array in place to keep kernel stack usage bounded.
        let p = base.as_ptr();
        // SAFETY: all fields are initialized before external publication.
        unsafe {
            (&raw mut (*p).next).write(AtomicPtr::new(p));
            (&raw mut (*p).leases).write(AtomicU64::new(0));
            (&raw mut (*p).pages).write(Returns::new());
            (&raw mut (*p).territory).write(UnsafeCell::new(Territory {
                map: Map::new(),
                slabs: 0,
            }));
            let slots = (&raw mut (*p).slots).cast::<Slot>();
            for i in 0..64 {
                slots.add(i).write(Slot::new());
            }
        }
        Self { base }
    }

    // SAFETY: header is live and the shard guard excludes other visitors
    // throughout the use of this Visit.
    pub unsafe fn existing(base: NonNull<Header>) -> Self {
        Self { base }
    }

    pub fn into_base(self) -> NonNull<Header> {
        self.base
    }

    // Collect completed returns. A local may release its lease after our
    // snapshot; we will see that slice on the next visit.
    fn refresh(&mut self, wanted: Option<Class>) -> Option<usize> {
        // SAFETY: only this visitor may access the territory. Remote writers
        // use incoming heads and the page-return words, never the map.
        let header = unsafe { self.base.as_ref() };
        let area = unsafe { &mut *header.territory.get() };
        area.map.reap(&header.pages);
        let mut released = area.slabs & !header.leases.load(Ordering::Acquire);
        while released != 0 {
            let idx = released.trailing_zeros() as usize;
            released &= released - 1;
            let slot = &header.slots[idx];
            // SAFETY: no outstanding lease; a new lease requires this visitor.
            unsafe { slot.drain() };
            let state = unsafe { &*slot.state() };
            if state.idle() {
                area.slabs &= !(1 << idx);
                area.map.release_slice(idx);
            } else if wanted.is_some_and(|class| state.fits(class)) {
                return Some(idx);
            }
        }
        None
    }

    pub fn lease(&mut self, class: Class) -> Option<Lease> {
        let existing = self.refresh(Some(class));
        // SAFETY: this visitor controls all unleased slices.
        let header = unsafe { self.base.as_ref() };
        let index = match existing {
            Some(idx) => idx,
            None => {
                let area = unsafe { &mut *header.territory.get() };
                let idx = area.map.take_slice()?;
                area.slabs |= 1 << idx;
                // SAFETY: take_slice exclusively reserves a whole empty slice.
                unsafe {
                    let start = self.base.as_ptr().cast::<u8>().add(idx * SLICE_SIZE);
                    (*header.slots[idx].state()).start(class, start);
                }
                idx
            }
        };
        header.leases.fetch_or(1 << index, Ordering::Relaxed);
        Some(Lease {
            header: self.base,
            index,
        })
    }

    pub fn pages(&mut self, count: usize, align: usize) -> Option<NonNull<u8>> {
        self.refresh(None);
        // SAFETY: only the visitor mutates the map. A successful reservation
        // pins a disjoint subrange until all its pages are published.
        unsafe {
            let area = &mut *self.base.as_ref().territory.get();
            let first = area.map.take_pages(count, align)?;
            Some(self.base.cast::<u8>().add(first * PAGE_SIZE))
        }
    }

    pub fn empty(&mut self) -> bool {
        self.refresh(None);
        // SAFETY: only this visitor mutates the occupancy map.
        unsafe { (*self.base.as_ref().territory.get()).map.empty() }
    }
}
