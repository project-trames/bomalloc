mod support;

use bomalloc_core::{Advice, Arena, CachedSource, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use support::{Backing, Owned};

const MIB: usize = 1 << 20;
const REGION: usize = 63 * MIB / 2;

struct Limited {
    backing: Backing,
    largest: usize,
    discards: AtomicUsize,
    reuses: AtomicUsize,
}

impl Limited {
    fn new(largest: usize) -> Self {
        Self {
            backing: Backing::default(),
            largest,
            discards: AtomicUsize::new(0),
            reuses: AtomicUsize::new(0),
        }
    }
}

// SAFETY: the tracking source receives the same layout it returned. Only
// whole relinquished ranges are modified, including in the reuse test.
unsafe impl SegmentSource for &Limited {
    const ADVISE: bool = true;

    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.size() > self.largest {
            return None;
        }
        (&self.backing).acquire(layout)
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        unsafe { (&self.backing).release(ptr, layout) };
    }

    unsafe fn advise(&self, p: NonNull<u8>, n: usize, kind: Advice) {
        assert_eq!(p.as_ptr().addr() % SLICE_SIZE, 0);
        assert_eq!(n % SLICE_SIZE, 0);
        match kind {
            Advice::Discard => {
                self.discards.fetch_add(n, Ordering::Relaxed);
                unsafe { p.as_ptr().write_bytes(0x99, n) };
            }
            Advice::Reuse => {
                self.reuses.fetch_add(n, Ordering::Relaxed);
            }
        }
    }
}

#[test]
fn a_rejected_region_falls_back_and_failure_rolls_back() {
    let source = Limited::new(2 * MIB);
    let cache = CachedSource::<_, 2>::new(&source);
    let arena = Arena::new(&cache, 3 * MIB);
    for align in [1, 8, 16, 64, 4096, 8192] {
        let layout = Layout::from_size_align(MIB + 7, align).unwrap();
        let ptr = arena.try_alloc(layout).unwrap();
        assert_eq!(ptr.as_ptr().addr() % align, 0);
        assert_eq!(arena.reserved(), layout.size());
        assert!((layout.size()..=layout.size() + 4096).contains(&cache.reserved()));
        unsafe {
            ptr.as_ptr().write(1);
            ptr.as_ptr().add(layout.size() - 1).write(2);
            arena.deallocate(ptr, layout);
        }
        assert_eq!(cache.reserved(), 0);
    }
    assert!(
        arena
            .try_alloc(Layout::from_size_align(3 * MIB, 64).unwrap())
            .is_none()
    );
    assert_eq!(arena.reserved(), 0);
    assert_eq!(cache.reserved(), 0);
}

#[test]
fn full_cache_uses_separate_mappings_and_preserves_live_prefixes() {
    let backing = Backing::default();
    let cache = CachedSource::<_, 1>::new(&backing);
    let arena = Arena::new(&cache, usize::MAX);
    let layout = Layout::from_size_align(16 * MIB, 4096).unwrap();
    let a = arena.try_alloc(layout).unwrap();
    assert_eq!(cache.reserved(), REGION);
    let b = arena.try_alloc(layout).unwrap();
    assert_ne!(a, b);
    assert!(cache.reserved() >= REGION + layout.size());
    unsafe {
        b.as_ptr().write(87);
    }
    let transfer = Owned::new(a, layout);
    thread::scope(|s| {
        let owner = &arena;
        s.spawn(move || {
            let (p, l) = transfer.into_parts();
            unsafe { owner.deallocate(p, l) };
        });
    });
    assert_eq!(cache.collect(), REGION);
    unsafe {
        assert_eq!(b.as_ptr().read(), 87);
        arena.deallocate(b, layout);
    }
    assert_eq!(cache.reserved(), 0);
}

#[test]
fn idle_groups_can_be_reused_without_discarding_a_live_neighbor() {
    let source = Limited::new(REGION);
    let cache = CachedSource::<_, 1>::new(&source);
    let arena = Arena::new(&cache, 8 * MIB);
    let l = Layout::from_size_align(MIB + 23, 16).unwrap();
    let a = arena.try_alloc(l).unwrap();
    let b = arena.try_alloc(l).unwrap();
    unsafe {
        b.as_ptr().write(0x42);
        b.as_ptr().add(l.size() - 1).write(0x17);
        arena.deallocate(a, l);
    }
    assert_eq!(cache.collect(), 0);
    assert_eq!(cache.collect(), 0);
    assert_eq!(source.discards.load(Ordering::Relaxed), MIB);
    let next = arena.try_alloc(l).unwrap();
    assert_eq!(next, a);
    assert_eq!(source.reuses.load(Ordering::Relaxed), MIB);
    unsafe {
        assert_eq!(b.as_ptr().read(), 0x42);
        assert_eq!(b.as_ptr().add(l.size() - 1).read(), 0x17);
        arena.deallocate(next, l);
        arena.deallocate(b, l);
    }
    assert_eq!(cache.collect(), REGION);
    let tiny = Layout::new::<usize>();
    let p = arena.try_alloc(tiny).unwrap();
    assert_eq!(cache.reserved(), SEGMENT_SIZE);
    unsafe { arena.deallocate(p, tiny) };
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}
