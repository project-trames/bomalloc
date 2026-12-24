mod support;

use bomalloc_core::{Advice, Arena, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::Barrier;
use std::sync::atomic::{AtomicUsize, Ordering};
use support::Backing;

struct Recording {
    source: Backing,
    discarded: AtomicUsize,
    reused: AtomicUsize,
    pause: Option<Barrier>,
}

impl Recording {
    fn new(pause: Option<Barrier>) -> Self {
        Self {
            source: Backing::default(),
            discarded: AtomicUsize::new(0),
            reused: AtomicUsize::new(0),
            pause,
        }
    }
}

// SAFETY: the underlying source owns the mapping. Only explicitly
// relinquished regions are overwritten by the test.
unsafe impl SegmentSource for &Recording {
    const ADVISE: bool = true;

    fn acquire(&self, l: Layout) -> Option<NonNull<u8>> {
        (&self.source).acquire(l)
    }

    unsafe fn release(&self, p: NonNull<u8>, l: Layout) {
        unsafe { (&self.source).release(p, l) };
    }

    unsafe fn advise(&self, p: NonNull<u8>, n: usize, advice: Advice) {
        let offset = p.as_ptr().addr() % SEGMENT_SIZE;
        assert!(offset >= SLICE_SIZE && offset + n <= SEGMENT_SIZE);
        assert_eq!(offset % SLICE_SIZE, 0);
        assert_eq!(n % SLICE_SIZE, 0);
        if advice == Advice::Discard {
            self.discarded.fetch_add(n, Ordering::Relaxed);
            if let Some(b) = &self.pause {
                b.wait();
                b.wait();
            }
            unsafe { p.as_ptr().write_bytes(0xa5, n) };
        } else {
            self.reused.fetch_add(n, Ordering::Relaxed);
        }
    }
}

#[test]
fn idle_slices_are_discarded_once_and_restored_before_reuse() {
    let log = Recording::new(None);
    let arena = Arena::new(&log, SEGMENT_SIZE);
    let l = Layout::from_size_align(SEGMENT_SIZE / 2, 4096).unwrap();
    let pin = Layout::new::<u64>();
    let a = arena.try_alloc(pin).unwrap();
    let b = arena.try_alloc(l).unwrap();
    unsafe {
        a.as_ptr().write(31);
        arena.deallocate(b, l);
    }
    assert_eq!(arena.collect(), 0);
    assert_eq!(arena.collect(), 0);
    assert_eq!(log.discarded.load(Ordering::Relaxed), l.size());
    let c = arena.try_alloc(l).unwrap();
    assert_eq!(b, c);
    assert_eq!(log.reused.load(Ordering::Relaxed), l.size());
    unsafe {
        assert_eq!(a.as_ptr().read(), 31);
        assert_eq!(c.as_ptr().read(), 0xa5);
        arena.deallocate(c, l);
        arena.deallocate(a, pin);
    }
    assert_eq!(arena.collect(), SEGMENT_SIZE);
    assert_eq!(log.discarded.load(Ordering::Relaxed), l.size());
}

#[test]
fn advice_pins_territory_but_allows_remote_release_and_growth() {
    let log = Recording::new(Some(Barrier::new(2)));
    let arena = Arena::new(&log, SEGMENT_SIZE * 2);
    let l = Layout::from_size_align(SEGMENT_SIZE / 2, 4096).unwrap();
    let pin = Layout::new::<u64>();
    let a = arena.try_alloc(pin).unwrap();
    let b = arena.try_alloc(l).unwrap();
    unsafe { arena.deallocate(b, l) };
    std::thread::scope(|scope| {
        let collector = scope.spawn(|| arena.collect());
        let pause = log.pause.as_ref().unwrap();
        pause.wait();
        unsafe { arena.deallocate(a, pin) };
        let freed = arena.collect();
        let c = arena.try_alloc(l);
        let charged = arena.reserved();
        pause.wait();
        collector.join().unwrap();
        assert_eq!(freed, 0);
        assert_eq!(charged, SEGMENT_SIZE * 2);
        assert_ne!(b, c.unwrap());
        unsafe { arena.deallocate(c.unwrap(), l) };
    });
    assert_eq!(arena.collect(), 2 * SEGMENT_SIZE);
}

#[test]
fn regrowth_skips_inflight_discard_and_restores_only_the_tail() {
    let log = Recording::new(Some(Barrier::new(2)));
    let arena = Arena::new(&log, SEGMENT_SIZE);
    let mut local = arena.local();
    let full = Layout::from_size_align(8 * SLICE_SIZE, 4 * SLICE_SIZE).unwrap();
    let small = Layout::from_size_align(SLICE_SIZE, full.align()).unwrap();
    let original = local.try_alloc(full).unwrap();
    let p = unsafe { local.try_realloc(original, full, small.size()).unwrap() };
    assert_eq!(p, original);
    unsafe { p.as_ptr().write(42) };
    std::thread::scope(|scope| {
        let collector = scope.spawn(|| arena.collect());
        let pause = log.pause.as_ref().unwrap();
        pause.wait();
        let result = unsafe { local.try_realloc(p, small, full.size()) };
        pause.wait();
        assert!(result.is_none());
        assert_eq!(collector.join().unwrap(), 0);
    });
    let q = unsafe { local.try_realloc(p, small, full.size()).unwrap() };
    assert_eq!(q, p);
    assert_eq!(log.discarded.load(Ordering::Relaxed), 7 * SLICE_SIZE);
    assert_eq!(log.reused.load(Ordering::Relaxed), 7 * SLICE_SIZE);
    unsafe {
        assert_eq!(q.as_ptr().read(), 42);
        q.as_ptr().add(full.size() - 1).write(19);
        local.deallocate(q, full);
    }
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}
