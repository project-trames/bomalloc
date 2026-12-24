mod support;

use bomalloc_core::{Arena, SEGMENT_SIZE, SLICE_SIZE};
use std::alloc::Layout;
use support::Backing;

#[test]
fn partial_masks_pin_the_segment_until_flush_or_drop() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    for size in [16, 1000, 1536, 2048, 4096, 4608] {
        let layout = Layout::from_size_align(size, 16).unwrap();
        let bound = (16384 / size).min(16);
        for count in [1, bound - 1, bound, bound + 1] {
            let mut owner = arena.local();
            let blocks: Vec<_> = (0..count)
                .map(|_| owner.try_alloc(layout).unwrap())
                .collect();
            drop(owner);
            let mut remote = arena.local_batched();
            for ptr in blocks {
                unsafe { remote.deallocate(ptr, layout) };
            }
            if count == bound {
                assert_eq!(arena.collect(), SEGMENT_SIZE);
            } else {
                assert_eq!(arena.collect(), 0);
                if count != 1 {
                    remote.flush();
                }
                drop(remote);
                assert_eq!(arena.collect(), SEGMENT_SIZE);
            }
            assert_eq!(arena.reserved(), 0);
        }
    }
}

#[test]
fn target_flip_and_quota_retry_publish_the_tail() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let layout = Layout::from_size_align(4096, 16).unwrap();
    let mut producer = arena.local();
    let mut blocks: Vec<_> = (0..63 * SLICE_SIZE / layout.size())
        .map(|_| producer.try_alloc(layout).unwrap())
        .collect();
    drop(producer);
    let mut consumer = arena.local_batched();
    let first = blocks.remove(0);
    let last = blocks.pop().unwrap();
    unsafe { consumer.deallocate(first, layout) };
    assert!(arena.try_alloc(layout).is_none());
    unsafe { consumer.deallocate(last, layout) };
    let a = arena.try_alloc(layout).unwrap();
    assert_eq!(a, first);
    let b = consumer.try_alloc(layout).unwrap();
    assert_eq!(b, last);
    unsafe {
        consumer.deallocate(a, layout);
        consumer.deallocate(b, layout);
        for p in blocks {
            consumer.deallocate(p, layout);
        }
    }
    drop(consumer);
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn shuffled_returns_cover_every_class_and_partial_bitmap_word() {
    use std::collections::BTreeSet;

    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut stride = 16usize;
    let mut classes = 0;
    while stride <= 4608 {
        let next = stride + (1 << stride.ilog2()).max(128) / 8;
        let capacity = SLICE_SIZE / stride;
        classes += 1;
        if cfg!(miri) && !matches!(stride, 16 | 144 | 480 | 512 | 4096 | 4608) {
            stride = next;
            continue;
        }
        let layout = Layout::from_size_align(stride, 16).unwrap();
        let mut owner = arena.local();
        let mut remote = arena.local_batched();
        let mut blocks: Vec<_> = (0..capacity)
            .map(|i| {
                let p = owner.try_alloc(layout).unwrap();
                assert_eq!(p.as_ptr().addr() % SLICE_SIZE, i * stride);
                p
            })
            .collect();
        let mut seed = 47u32;
        for i in (1..capacity).rev() {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            blocks.swap(i, seed as usize % (i + 1));
        }
        // Leave one object live in the original lease. A new lease must
        // be able to recover exactly the other objects from all words.
        let pin = blocks.pop().unwrap();
        let mut expected: BTreeSet<_> = blocks.iter().map(|p| p.as_ptr().addr()).collect();
        for p in blocks.drain(..) {
            unsafe { remote.deallocate(p, layout) };
        }
        remote.flush();
        owner.flush();
        assert_eq!(arena.collect(), 0);
        for _ in 1..capacity {
            let p = owner.try_alloc(layout).unwrap();
            assert!(
                expected.remove(&p.as_ptr().addr()),
                "duplicate or missed return at stride {stride}"
            );
            blocks.push(p);
        }
        assert!(expected.is_empty());
        blocks.push(pin);
        for p in blocks {
            unsafe { remote.deallocate(p, layout) };
        }
        remote.flush();
        owner.flush();
        assert_eq!(arena.collect(), SEGMENT_SIZE);
        stride = next;
    }
    assert_eq!(classes, 49);
}
