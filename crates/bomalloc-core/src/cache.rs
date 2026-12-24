//! Optional, bounded reuse for large requests. The core arena and its
//! quotas have no dependency on this policy.
use core::alloc::Layout;
use core::cell::UnsafeCell;
use core::ptr::NonNull;
use core::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

use crate::pages::{Map, Returns, runs};
use crate::{Advice, SegmentSource};

// Reuse the 512-bit map with 64 KiB units. The map reserves indices
// 0..8 for a header. Here the metadata is external, so map only the
// remaining 504 units and subtract that bias on address translation.
const UNIT: usize = 64 * 1024;
const BIAS: usize = 8;
const GROUP: usize = BIAS * UNIT;
const REGION: Layout = match Layout::from_size_align(504 * UNIT, UNIT) {
    Ok(layout) => layout,
    Err(_) => panic!("invalid cache geometry"),
};

struct Region {
    base: Option<NonNull<u8>>,
    map: Map,
}

struct Slot {
    busy: AtomicBool,
    returns: Returns,
    region: UnsafeCell<Region>,
}

// SAFETY: all region access is serialized by a successful try_visit.
// Returns can only set bits for their own still-live runs.
unsafe impl Sync for Slot {}
// SAFETY: the source must support cross-context returns. Moving this
// exclusively owned metadata does not move any backing allocation.
unsafe impl Send for Slot {}

impl Slot {
    const fn new() -> Self {
        Self {
            busy: AtomicBool::new(false),
            returns: Returns::new(),
            region: UnsafeCell::new(Region {
                base: None,
                map: Map::new(),
            }),
        }
    }

    fn try_visit<T>(&self, visit: impl FnOnce(&mut Region) -> T) -> Option<T> {
        self.busy
            .compare_exchange(false, true, Ordering::Acquire, Ordering::Relaxed)
            .ok()?;
        // SAFETY: only one visitor can enter. This closure contains
        // allocator operations only. A source must not unwind.
        let region = unsafe { &mut *self.region.get() };
        region.map.reap(&self.returns);
        let result = visit(region);
        self.busy.store(false, Ordering::Release);
        Some(result)
    }
}

impl Region {
    fn advise<S: SegmentSource>(&mut self, base: NonNull<u8>, source: &S, kind: Advice) {
        if S::ADVISE {
            runs(self.map.advice(kind), |start, count| {
                // SAFETY: group zero is permanently unavailable. These
                // groups are exclusively owned by the current visitor.
                unsafe { source.advise(base.add((start - 1) * GROUP), count * GROUP, kind) };
            });
        }
    }
}

// Only the selected large requests use this prefix. Their exact
// layout determines the padding and number of units. Do not infer
// membership by inspecting a concurrently recycled region address.
#[repr(C)]
#[derive(Clone, Copy)]
struct Location {
    slot: usize,
    start: usize,
}

fn selected(layout: Layout) -> bool {
    (1024 * 1024 < layout.size() && layout.size() <= 16 * 1024 * 1024) && layout.align() <= 4096
}

fn padded(layout: Layout) -> (usize, Layout) {
    let offset = layout.align().max(size_of::<Location>());
    // SAFETY: selected sizes are bounded by 16 MiB and offset by 4096.
    (offset, unsafe {
        Layout::from_size_align_unchecked(
            layout.size() + offset,
            layout.align().max(align_of::<Location>()),
        )
    })
}

/// A source adapter for variable large allocations. Use `&CachedSource`
/// as the arena's source. Each of the N regions can keep up to 31.5 MiB
/// mapped, allocated lazily. Requests above 1 MiB through 16 MiB with
/// alignment at most 4 KiB share variable-length 64 KiB runs. A busy,
/// full or unavailable cache falls back to a separate source allocation.
///
/// An arena's limit still counts its own requested bytes. Use the original
/// source directly for a hard limit on underlying backing requests.
pub struct CachedSource<S: SegmentSource, const N: usize> {
    source: S,
    slots: [Slot; N],
    mapped: AtomicUsize,
}

impl<S: SegmentSource, const N: usize> CachedSource<S, N> {
    /// Construct an empty cache without acquiring backing memory.
    pub const fn new(source: S) -> Self {
        Self {
            source,
            slots: [const { Slot::new() }; N],
            mapped: AtomicUsize::new(0),
        }
    }

    /// Snapshot of backing bytes including idle regions, prefixes on
    /// separate large allocations and requests that bypass the cache.
    pub fn reserved(&self) -> usize {
        self.mapped.load(Ordering::Relaxed)
    }

    fn map(&self, layout: Layout) -> Option<NonNull<u8>> {
        let result = self.source.acquire(layout)?;
        self.mapped.fetch_add(layout.size(), Ordering::Relaxed);
        Some(result)
    }

    unsafe fn unmap(&self, ptr: NonNull<u8>, layout: Layout) {
        // SAFETY: original backing pointer and corresponding request.
        unsafe { self.source.release(ptr, layout) };
        self.mapped.fetch_sub(layout.size(), Ordering::Relaxed);
    }

    fn separate(&self, layout: Layout) -> Option<NonNull<u8>> {
        self.map(layout).or_else(|| {
            if self.collect() == 0 {
                None
            } else {
                self.map(layout)
            }
        })
    }

    fn allocate_run(&self, layout: Layout) -> Option<(NonNull<u8>, Location)> {
        let count = layout.size().div_ceil(UNIT);
        for (slot, entry) in self.slots.iter().enumerate() {
            let choice = entry.try_visit(|region| {
                let base = match region.base {
                    Some(p) => p,
                    None => *region.base.insert(self.map(REGION)?),
                };
                let start = region.map.take_pages(count, 1)?;
                region.advise(base, &self.source, Advice::Reuse);
                // SAFETY: this region now owns a disjoint range starting
                // after the bias. The publication below will pin it.
                let ptr = unsafe { base.add((start - BIAS) * UNIT) };
                Some((ptr, Location { slot, start }))
            });
            if let Some(found) = choice.flatten() {
                return Some(found);
            }
        }
        Some((self.separate(layout)?, Location { slot: N, start: 0 }))
    }

    /// Discard fully idle groups and return completely empty regions.
    /// Busy regions are skipped. Returns bytes released to the source.
    pub fn collect(&self) -> usize {
        let mut bytes = 0;
        for slot in &self.slots {
            slot.try_visit(|region| {
                let Some(base) = region.base else { return };
                if region.map.empty() {
                    region.base = None;
                    region.map = Map::new();
                    // SAFETY: all runs have returned and no visitor can
                    // allocate from this region until the guard releases.
                    unsafe { self.unmap(base, REGION) };
                    bytes += REGION.size();
                } else {
                    region.advise(base, &self.source, Advice::Discard);
                }
            });
        }
        bytes
    }
}

impl<S: SegmentSource, const N: usize> Drop for CachedSource<S, N> {
    fn drop(&mut self) {
        self.collect();
    }
}

// SAFETY: the source owns disjoint backing allocations. The map subdivides
// only selected requests. A slot remains live until every run is returned.
unsafe impl<S: SegmentSource, const N: usize> SegmentSource for &CachedSource<S, N> {
    const ADVISE: bool = S::ADVISE;

    unsafe fn advise(&self, ptr: NonNull<u8>, length: usize, advice: Advice) {
        // SAFETY: the arena's highly aligned segments bypass this cache.
        unsafe { self.source.advise(ptr, length, advice) };
    }

    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if !selected(layout) {
            return self.separate(layout);
        }
        let (offset, actual) = padded(layout);
        let (base, location) = self.allocate_run(actual)?;
        // SAFETY: actual has room for the aligned prefix and the payload.
        unsafe {
            base.cast::<Location>().write(location);
            Some(base.add(offset))
        }
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        if !selected(layout) {
            return unsafe { self.unmap(ptr, layout) };
        }
        let (offset, actual) = padded(layout);
        // SAFETY: the live pointer and exact layout recover the prefix.
        let base = unsafe { ptr.sub(offset) };
        let location = unsafe { base.cast::<Location>().read() };
        if location.slot == N {
            unsafe { self.unmap(base, actual) };
        } else {
            // No accesses to the block or its prefix after publication.
            self.slots[location.slot]
                .returns
                .publish(location.start, actual.size().div_ceil(UNIT));
        }
    }
}
