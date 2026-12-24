mod support;

use bomalloc_core::{Arena, PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE, SegmentSource};
use std::alloc::Layout;
use std::ptr::NonNull;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use support::{Backing, Owned};

fn layout(size: usize, align: usize) -> Layout {
    Layout::from_size_align(size, align).unwrap()
}

#[test]
fn layout_boundaries_and_local_reuse() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 8 * SEGMENT_SIZE);
    let mut local = arena.local();
    assert!(local.try_alloc(layout(0, 1)).is_none());
    assert_eq!(arena.reserved(), 0);
    let mut live = Vec::new();
    for (i, size) in [
        1, 15, 16, 17, 127, 128, 129, 257, 4095, 4096, 4097, 8192, 16384, 32767, 32768, 32769,
        65536, 262145, 1048575, 1048576, 1048577,
    ]
    .into_iter()
    .enumerate()
    {
        let l = layout(size, 1 << (i % 13));
        let p = local.try_alloc(l).unwrap();
        let item = Owned::new(p, l);
        unsafe { p.as_ptr().write_bytes(i as u8, size) };
        live.push(item);
    }
    for (i, item) in live.into_iter().enumerate().rev() {
        let (p, l) = item.into_parts();
        let bytes = unsafe { std::slice::from_raw_parts(p.as_ptr(), l.size()) };
        assert!(bytes == vec![i as u8; l.size()].as_slice());
        unsafe { local.deallocate(p, l) };
        if l.size() <= PAGE_SIZE {
            let again = local.try_alloc(l).unwrap();
            assert_eq!(again, p);
            unsafe { local.deallocate(again, l) };
        }
    }
    local.flush();
    let reserved = arena.reserved();
    assert_eq!(arena.collect(), reserved);
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn tiny_high_alignments_and_direct_charging() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 3 * SEGMENT_SIZE);
    let mut local = arena.local();
    for shift in 0..=22 {
        let l = layout(7, 1 << shift);
        let before = arena.reserved();
        let ptr = local.try_alloc(l).unwrap();
        assert_eq!(ptr.as_ptr().addr() % l.align(), 0);
        if l.align() >= SEGMENT_SIZE {
            assert_eq!(arena.reserved(), before + 7);
        }
        unsafe {
            ptr.as_ptr().write_bytes(42, l.size());
            arena.deallocate(ptr, l);
        }
    }
}

#[test]
fn seven_header_bearing_pages_fit_each_slice_without_overlapping() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let l = layout(4368, 16);
    let mut owner = arena.local();
    let mut blocks = Vec::new();
    for i in 0..(SEGMENT_SIZE / SLICE_SIZE - 1) * 7 {
        let p = owner.try_alloc(l).unwrap();
        assert_eq!(p.as_ptr().addr() % SLICE_SIZE, i % 7 * 4608);
        unsafe {
            p.as_ptr().write(i as u8);
            p.as_ptr().add(l.size() - 1).write(!(i as u8));
        }
        blocks.push(p);
    }
    assert!(owner.try_alloc(l).is_none());
    for (i, p) in blocks.into_iter().enumerate() {
        unsafe {
            assert_eq!(p.as_ptr().read(), i as u8);
            assert_eq!(p.as_ptr().add(l.size() - 1).read(), !(i as u8));
            arena.deallocate(p, l);
        }
    }
    owner.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn four_kib_plus_one_with_page_alignment_uses_two_pages() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let l = layout(PAGE_SIZE + 1, PAGE_SIZE);
    let mut live = Vec::new();
    for _ in 0..(SEGMENT_SIZE - SLICE_SIZE) / (2 * PAGE_SIZE) {
        live.push(arena.try_alloc(l).unwrap());
    }
    assert!(arena.try_alloc(l).is_none());
    assert_eq!(arena.reserved(), SEGMENT_SIZE);
    let first = live.pop().unwrap();
    unsafe { arena.deallocate(first, l) };
    let reused = arena.try_alloc(l).unwrap();
    assert_eq!(first, reused);
    live.push(reused);
    for p in live {
        unsafe { arena.deallocate(p, l) };
    }
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn parked_local_does_not_prevent_adoption_or_last_remote_return() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let l = layout(32, 8);
    let mut owner = arena.local();
    let a = owner.try_alloc(l).unwrap();
    let b = owner.try_alloc(l).unwrap();
    let item = Owned::new(a, l);
    owner.flush();
    thread::scope(|s| {
        let arena = &arena;
        s.spawn(move || {
            let (a, l) = item.into_parts();
            unsafe { arena.deallocate(a, l) };
            assert_eq!(arena.collect(), 0);
            let mut adopter = arena.local();
            let reused = adopter.try_alloc(l).unwrap();
            assert_eq!(reused, a);
            unsafe { adopter.deallocate(reused, l) };
        });
    });
    assert_eq!(arena.collect(), 0);
    unsafe { arena.deallocate(b, l) };
    assert_eq!(arena.collect(), SEGMENT_SIZE);
    assert!(owner.try_alloc(l).is_some()); // pooled storage returned by arena drop
}

#[test]
fn live_lease_blocks_retirement_until_flush() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local();
    let l = layout(64, 16);
    let p = local.try_alloc(l).unwrap();
    unsafe { arena.deallocate(p, l) };
    assert_eq!(arena.collect(), 0);
    local.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn pressure_drops_local_leases_before_retry() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local();
    let small = layout(88, 1);
    let p = local.try_alloc(small).unwrap();
    let direct = layout(SEGMENT_SIZE, 64);
    assert!(local.try_alloc(direct).is_none());
    unsafe { local.deallocate(p, small) };
    let big = local.try_alloc(direct).unwrap();
    assert_eq!(arena.reserved(), SEGMENT_SIZE);
    unsafe { local.deallocate(big, direct) };
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn source_failure_rolls_back_quota() {
    struct Failing(AtomicUsize);
    // SAFETY: never returns storage.
    unsafe impl SegmentSource for &Failing {
        fn acquire(&self, _: Layout) -> Option<NonNull<u8>> {
            self.0.fetch_add(1, Ordering::Relaxed);
            None
        }
        unsafe fn release(&self, _: NonNull<u8>, _: Layout) {
            unreachable!()
        }
    }
    let source = Failing(AtomicUsize::new(0));
    let arena = Arena::new(&source, SEGMENT_SIZE);
    for size in [16, 4097, SEGMENT_SIZE] {
        assert!(arena.try_alloc(layout(size, 1)).is_none());
        assert_eq!(arena.reserved(), 0);
    }
    assert_eq!(source.0.load(Ordering::Relaxed), 6);
    assert!(arena.try_alloc(layout(SEGMENT_SIZE + 1, 1)).is_none());
    assert_eq!(source.0.load(Ordering::Relaxed), 6);
}

#[test]
fn resize_preserves_data_and_cannot_lose_the_old_object_on_failure() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local();
    let mut l = layout(145, 16);
    let mut p = local.try_alloc(l).unwrap();
    // SAFETY: every success transfers the original pointer to the new layout.
    unsafe {
        p.as_ptr().write_bytes(0x55, l.size());
        for n in [159, 4097, 16000, 6000, 300] {
            let next = local.try_realloc(p, l, n).unwrap();
            if n == 159 || n == 6000 {
                assert_eq!(p, next);
            }
            p = next;
            l = layout(n, 16);
            assert_eq!(std::slice::from_raw_parts(p.as_ptr(), 145), &[0x55; 145]);
        }
        for n in [0, usize::MAX, SEGMENT_SIZE] {
            assert!(local.try_realloc(p, l, n).is_none());
            assert_eq!(std::slice::from_raw_parts(p.as_ptr(), 145), &[0x55; 145]);
        }
        local.deallocate(p, l);
    }
    local.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn zeroed_reuse_clears_old_links_and_payload() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE * 2);
    let mut local = arena.local();
    for n in [1, 63, 4096, 4097, 65536, SEGMENT_SIZE] {
        let l = layout(n, 16);
        let p = local.try_alloc(l).unwrap();
        unsafe {
            p.as_ptr().write_bytes(0xa5, n);
            local.deallocate(p, l);
            let q = local.try_alloc_zeroed(l).unwrap();
            assert!(std::slice::from_raw_parts(q.as_ptr(), n) == vec![0; n].as_slice());
            local.deallocate(q, l);
        }
    }
}
