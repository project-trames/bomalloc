mod support;

use bomalloc_core::{Arena, PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use support::Backing;

const CAPACITY: usize = (SEGMENT_SIZE - SLICE_SIZE) / PAGE_SIZE;

#[test]
fn impossible_runs_do_not_consume_a_grant() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    for (count, align) in [
        (0, 1),
        (1, 0),
        (3, 3),
        (505, 1),
        (257, 256),
        (1, 512),
        (usize::MAX, 1),
        (1, usize::MAX),
    ] {
        assert!(arena.try_zeroed_pages(count, align).is_none());
    }
    assert_eq!(arena.reserved(), 0);
    let run = arena.try_zeroed_pages(256, 256).unwrap();
    assert_eq!(run.as_ptr().addr() % (256 * PAGE_SIZE), 0);
    assert!(arena.try_zeroed_pages(249, 1).is_none());
    let rest = arena.try_zeroed_pages(248, 1).unwrap();
    assert!(arena.try_zeroed_pages(1, 1).is_none());
    drop((run, rest));
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn splitting_around_word_boundaries_allows_independent_reuse() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut prefix = arena.try_zeroed_pages(CAPACITY, 1).unwrap();
    assert_eq!(prefix.len(), CAPACITY * PAGE_SIZE);
    assert!(prefix.split_off(0).is_none());
    assert!(prefix.split_off(CAPACITY).is_none());
    assert_eq!(prefix.page_count(), CAPACITY);
    let mut middle = prefix.split_off(55).unwrap();
    let mut tail = middle.split_off(67).unwrap();
    prefix[0] = 91;
    tail[0] = 75;
    middle.fill(0x4d);
    let address = middle.as_ptr().addr();
    std::thread::scope(|scope| scope.spawn(move || drop(middle)).join().unwrap());
    assert_eq!(arena.collect(), 0);
    let fresh = arena.try_zeroed_pages(67, 1).unwrap();
    assert_eq!(fresh.as_ptr().addr(), address);
    assert_eq!(fresh[0], 0);
    assert_eq!(fresh[fresh.len() - 1], 0);
    if !cfg!(miri) {
        assert!(fresh.iter().all(|b| *b == 0));
    }
    assert_eq!(prefix[0], 91);
    assert_eq!(tail[0], 75);
    drop((tail, fresh, prefix));
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

struct Inspect(Backing);

// SAFETY: inspect a known initialized page after the sole arena returns
// the entire grant. The backing verifies the original layout and address.
unsafe impl SegmentSource for &Inspect {
    fn acquire(&self, l: Layout) -> Option<NonNull<u8>> {
        let p = (&self.0).acquire(l)?;
        // Keep the inspection valid even if a future allocator changes
        // its placement policy and this test fails.
        unsafe { p.as_ptr().write_bytes(0, l.size()) };
        Some(p)
    }
    unsafe fn release(&self, p: NonNull<u8>, l: Layout) {
        assert_eq!(l.size(), SEGMENT_SIZE);
        let page = unsafe {
            std::slice::from_raw_parts(p.as_ptr().add(SEGMENT_SIZE - PAGE_SIZE), PAGE_SIZE)
        };
        assert!(page.iter().all(|b| *b == 0x5a));
        unsafe { (&self.0).release(p, l) };
    }
}

#[test]
fn a_single_return_never_stores_an_intrusive_link_in_the_page() {
    let backing = Inspect(Backing::default());
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut page = arena.try_zeroed_pages(1, 1).unwrap();
    assert_eq!(
        page.as_ptr().addr() % SEGMENT_SIZE,
        SEGMENT_SIZE - PAGE_SIZE
    );
    page.fill(0x5a);
    drop(page);
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}
