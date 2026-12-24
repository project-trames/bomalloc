mod support;

use bomalloc_core::{Arena, CachedSource, SEGMENT_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::Mutex;
use std::sync::atomic::{AtomicUsize, Ordering};
use support::Backing;

#[derive(Default)]
struct Placement {
    backing: Backing,
    requests: Mutex<Vec<u32>>,
    unrestricted: AtomicUsize,
}

// SAFETY: both acquisition paths delegate to the same checked source.
// Decline one logical domain without changing allocation ownership.
unsafe impl SegmentSource for &Placement {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        self.unrestricted.fetch_add(1, Ordering::Relaxed);
        (&self.backing).acquire(layout)
    }

    fn acquire_segment(&self, locality: u32) -> Option<NonNull<u8>> {
        self.requests.lock().unwrap().push(locality);
        if locality == u32::MAX {
            return None;
        }
        (&self.backing).acquire(Layout::from_size_align(SEGMENT_SIZE, SEGMENT_SIZE).unwrap())
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        unsafe { (&self.backing).release(ptr, layout) }
    }
}

fn segment(p: *const u8) -> usize {
    p.addr() / SEGMENT_SIZE
}

#[test]
fn prefer_matching_space_then_new_local_backing_then_spare_remote_space() {
    let source = Placement::default();
    let cache = CachedSource::<_, 2>::new(&source);
    let arena = Arena::new(&cache, 2 * SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    let layout = Layout::from_size_align(80, 8).unwrap();
    local.set_locality(Some(17));
    let first = local.try_alloc(layout).unwrap();
    let run = arena.try_zeroed_pages_in(5, 8, Some(17)).unwrap();
    let a = segment(first.as_ptr());
    assert_eq!(a, segment(run.as_ptr()));
    local.set_locality(Some(2));
    let other = local.try_alloc(layout).unwrap();
    let b = segment(other.as_ptr());
    assert_ne!(a, b);
    let remote = arena.try_zeroed_pages_in(8, 1, Some(3)).unwrap();
    assert!([a, b].contains(&segment(remote.as_ptr())));
    assert_eq!(source.requests.lock().unwrap().as_slice(), &[17, 2]);
    assert_eq!(source.unrestricted.load(Ordering::Relaxed), 0);
    assert_eq!(cache.reserved(), 2 * SEGMENT_SIZE);
    unsafe {
        local.deallocate(first, layout);
        local.deallocate(other, layout);
    }
    std::thread::scope(|s| s.spawn(move || drop((run, remote))).join().unwrap());
    drop(local);
    assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);
    assert_eq!(cache.reserved(), 0);
}

#[test]
fn changing_domains_closes_bins_and_subsequent_returns_respect_the_hint() {
    for size in [96, 8192] {
        let source = Placement::default();
        let arena = Arena::new(&source, 3 * SEGMENT_SIZE);
        let layout = Layout::from_size_align(size, 16).unwrap();
        let mut local = arena.local_buffered();
        local.set_locality(Some(1));
        let live = local.try_alloc(layout).unwrap();
        let warm = local.try_alloc(layout).unwrap();
        unsafe { local.deallocate(warm, layout) };
        local.set_locality(Some(1));
        assert_eq!(local.try_alloc(layout).unwrap(), warm);
        unsafe { local.deallocate(warm, layout) };
        local.set_locality(Some(2));
        let new = local.try_alloc(layout).unwrap();
        assert_ne!(segment(live.as_ptr()), segment(new.as_ptr()));
        unsafe { local.deallocate(live, layout) };
        let again = local.try_alloc(layout).unwrap();
        assert_eq!(segment(again.as_ptr()), segment(new.as_ptr()));
        unsafe {
            local.deallocate(new, layout);
            local.deallocate(again, layout);
        }
        local.set_locality(None);
        assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);
        assert_eq!(source.requests.lock().unwrap().as_slice(), &[1, 2]);
    }
}

#[test]
fn declined_hint_rolls_back_charge_and_reuses_neutral_space() {
    let source = Placement::default();
    let arena = Arena::new(&source, 2 * SEGMENT_SIZE);
    let a = arena.try_zeroed_pages_in(1, 1, Some(u32::MAX)).unwrap();
    let b = arena.try_zeroed_pages_in(1, 1, Some(u32::MAX)).unwrap();
    assert_eq!(segment(a.as_ptr()), segment(b.as_ptr()));
    assert_eq!(arena.reserved(), SEGMENT_SIZE);
    assert_eq!(source.unrestricted.load(Ordering::Relaxed), 1);
    assert_eq!(source.requests.lock().unwrap().as_slice(), &[u32::MAX; 2]);
    drop((a, b));
    assert_eq!(arena.collect(), SEGMENT_SIZE);
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn page_growth_respects_a_changed_domain() {
    let source = Placement::default();
    let arena = Arena::new(&source, 2 * SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    let full = Layout::from_size_align(65536, 16).unwrap();
    let small = Layout::from_size_align(8192, 16).unwrap();
    local.set_locality(Some(1));
    let p = local.try_alloc(full).unwrap();
    unsafe {
        let shrunk = local.try_realloc(p, full, small.size()).unwrap();
        let same = local.try_realloc(shrunk, small, full.size()).unwrap();
        assert_eq!(same, p);
        let shrunk = local.try_realloc(same, full, small.size()).unwrap();
        local.set_locality(Some(2));
        let moved = local.try_realloc(shrunk, small, full.size()).unwrap();
        assert_ne!(segment(moved.as_ptr()), segment(p.as_ptr()));
        local.deallocate(moved, full);
    }
    assert_eq!(source.requests.lock().unwrap().as_slice(), &[1, 2]);
    assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);
}
