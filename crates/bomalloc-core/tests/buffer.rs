mod support;

use bomalloc_core::{Arena, SEGMENT_SIZE};
use std::alloc::Layout;
use std::thread;
use support::{Backing, Owned};

#[test]
fn same_bin_reuse_covers_the_whole_new_layout() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    for (a, b, align) in [
        (1, 16, 16),
        (17, 32, 32),
        (4095, 4096, 4096),
        (4097, 8192, 4096),
        (61441, 65536, 4096),
    ] {
        let small = Layout::from_size_align(a, 1).unwrap();
        let large = Layout::from_size_align(b, align).unwrap();
        let p = local.try_alloc(small).unwrap();
        unsafe { local.deallocate(p, small) };
        let q = local.try_alloc_zeroed(large).unwrap();
        assert_eq!(p, q);
        assert_eq!(q.as_ptr().addr() % align, 0);
        unsafe {
            assert_eq!(q.as_ptr().add(b - 1).read(), 0);
            q.as_ptr().add(b - 1).write(9);
            local.deallocate(q, large);
        }
    }
    local.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}

#[test]
fn local_pressure_drains_bins_before_retrying_a_direct_request() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    for size in [1, 127, 4096, 4097, 32768, 65536] {
        let layout = Layout::from_size_align(size, 16).unwrap();
        let p = local.try_alloc(layout).unwrap();
        unsafe { local.deallocate(p, layout) };
    }
    assert_eq!(arena.collect(), 0);
    let request = Layout::from_size_align(SEGMENT_SIZE, SEGMENT_SIZE).unwrap();
    let p = local.try_alloc(request).unwrap();
    unsafe { local.deallocate(p, request) };
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn foreign_blocks_pin_their_original_allocations_until_drop() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE * 4);
    let mut consumer = arena.local_buffered();
    for size in [64, 4096, 8192, 65536] {
        let layout = Layout::from_size_align(size, 16).unwrap();
        let own = consumer.try_alloc(layout).unwrap();
        let batch = thread::scope(|s| {
            s.spawn(|| {
                let mut producer = arena.local();
                (0..37)
                    .map(|i| {
                        let ptr = producer.try_alloc(layout).unwrap();
                        unsafe { ptr.as_ptr().write(i) };
                        Owned::new(ptr, layout)
                    })
                    .collect::<Vec<_>>()
            })
            .join()
            .unwrap()
        });
        let first = batch.len();
        for (i, obj) in batch.into_iter().enumerate() {
            let (p, l) = obj.into_parts();
            unsafe {
                assert_eq!(p.as_ptr().read(), i as u8);
                consumer.deallocate(p, l);
            }
        }
        arena.collect();
        let mut reused = Vec::new();
        for i in 0..first {
            let p = consumer.try_alloc(layout).unwrap();
            assert_ne!(p, own);
            unsafe { p.as_ptr().write(i as u8) };
            reused.push(p);
        }
        for (i, p) in reused.into_iter().enumerate() {
            unsafe {
                assert_eq!(p.as_ptr().read(), i as u8);
                consumer.deallocate(p, layout);
            }
        }
        unsafe { consumer.deallocate(own, layout) };
    }
    drop(consumer);
    arena.collect();
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn stricter_page_alignment_and_shrinks_bypass_incompatible_bins() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    let regular = Layout::from_size_align(5000, 16).unwrap();
    let aligned = Layout::from_size_align(5000, 65536).unwrap();
    let p = local.try_alloc(regular).unwrap();
    unsafe { local.deallocate(p, regular) };
    let q = local.try_alloc(aligned).unwrap();
    assert_ne!(q, p);
    assert_eq!(q.as_ptr().addr() % 65536, 0);
    unsafe {
        let small = local.try_realloc(q, aligned, 1).unwrap();
        assert_eq!(small, q);
        local.deallocate(small, Layout::from_size_align(1, 65536).unwrap());
    }
    let again = local.try_alloc(regular).unwrap();
    assert_eq!(again, p);
    unsafe { local.deallocate(again, regular) };
    local.flush();
    assert_eq!(arena.collect(), SEGMENT_SIZE);
}
