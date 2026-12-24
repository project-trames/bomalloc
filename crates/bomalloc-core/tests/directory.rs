//! Leave room to grow: a bad hint must be visible as an extra segment,
//! not hidden by the full collection and retry on a tight budget.
mod support;

use bomalloc_core::{Arena, PAGE_SIZE, SEGMENT_SIZE};
use std::alloc::Layout;
use std::ptr::NonNull;
use support::{Backing, Owned};

fn layout(pages: usize) -> Layout {
    Layout::from_size_align(pages * PAGE_SIZE, PAGE_SIZE).unwrap()
}

fn take(arena: &Arena<&Backing>, pages: usize) -> NonNull<u8> {
    arena.try_alloc(layout(pages)).unwrap()
}

fn segment(ptr: *const u8) -> usize {
    ptr.addr() / SEGMENT_SIZE
}

#[test]
fn arena_remote_return_reopens_a_previously_full_chain() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
    let p = take(&arena, 252);
    for _ in 0..3 {
        take(&arena, 252);
    }
    let block = Owned::new(p, layout(252));
    std::thread::scope(|scope| {
        let arena = &arena;
        scope.spawn(move || {
            let (p, l) = block.into_parts();
            unsafe { arena.deallocate(p, l) };
        });
    });
    assert_eq!(take(&arena, 252), p);
    assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
}

#[test]
fn cached_pages_become_visible_on_flush_and_drop() {
    for flush in [false, true] {
        let backing = Backing::default();
        let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
        let mut local = arena.local_buffered();
        let p = local.try_alloc(layout(32)).unwrap();
        unsafe { local.deallocate(p, layout(32)) };
        for pages in [216, 256, 32, 216, 256] {
            take(&arena, pages);
        }
        assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
        if flush {
            local.flush();
        } else {
            drop(local);
        }
        assert_eq!(take(&arena, 32), p);
        assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
    }
}

#[test]
fn shrinking_a_run_reopens_the_tail() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
    let p = take(&arena, 252);
    for pages in [252, 124, 124, 256] {
        take(&arena, pages);
    }
    let mut local = arena.local();
    let q = unsafe { local.try_realloc(p, layout(252), 128 * PAGE_SIZE) };
    assert_eq!(q, Some(p));
    assert_eq!(take(&arena, 124), unsafe { p.add(128 * PAGE_SIZE) });
}

#[test]
fn split_run_drop_reopens_the_chain() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
    let mut pages = arena.try_zeroed_pages(504, 1).unwrap();
    let tail = pages.split_off(380).unwrap();
    let address = tail.as_ptr().addr();
    for count in [124, 124, 256] {
        take(&arena, count);
    }
    std::thread::scope(|s| {
        s.spawn(move || drop(tail));
    });
    assert_eq!(take(&arena, 124).as_ptr().addr(), address);
}

#[test]
fn a_held_slab_can_later_complete_a_contiguous_run() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
    let mut local = arena.local();
    let small = Layout::new::<u64>();
    let p = local.try_alloc(small).unwrap();
    // The first segment has eight free pages beside its leased slab.
    for pages in [240, 248, 16, 232, 256] {
        take(&arena, pages);
    }
    unsafe { arena.deallocate(p, small) };
    drop(local);
    assert_eq!(segment(take(&arena, 16).as_ptr()), segment(p.as_ptr()));
    assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
}

#[test]
fn strict_alignment_and_locality_misses_do_not_exclude_an_ordinary_fit() {
    for tagged in [false, true] {
        let backing = Backing::default();
        let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
        let first = take(&arena, 256);
        take(&arena, 184);
        // Only pages 8..72 remain. They cannot satisfy a 64-page
        // alignment nor a preference for a separately tagged segment.
        let other = if tagged {
            arena.try_zeroed_pages_in(64, 1, Some(9))
        } else {
            arena.try_zeroed_pages(64, 64)
        }
        .unwrap();
        assert_ne!(segment(other.as_ptr()), segment(first.as_ptr()));
        assert_eq!(segment(take(&arena, 64).as_ptr()), segment(first.as_ptr()));
    }
}

#[test]
fn smaller_runs_and_new_heads_are_still_considered() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 18 * SEGMENT_SIZE);
    let first = take(&arena, 256);
    // The seventeenth segment is prepended to the first chain.
    let mut latest = first;
    for _ in 1..17 {
        latest = take(&arena, 256);
    }
    assert_eq!(
        segment(take(&arena, 248).as_ptr()),
        segment(latest.as_ptr())
    );
    assert_eq!(segment(take(&arena, 248).as_ptr()), segment(first.as_ptr()));
    assert_eq!(arena.reserved(), 17 * SEGMENT_SIZE);
}
