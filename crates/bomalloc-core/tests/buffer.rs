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
        (4097, 4608, 512),
        (4609, 8192, 4096),
        (65537, 69632, 4096),
        (126977, 131072, 4096),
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
fn resize_fallback_reuses_the_destination_bin_and_returns_to_the_source_bin() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    for (size, target, align) in [(17, 129, 16), (4097, 4609, 512), (4096, 131072, 4096)] {
        let small = Layout::from_size_align(size, align).unwrap();
        let large = Layout::from_size_align(target, align).unwrap();
        let p = local.try_alloc(small).unwrap();
        let cached = local.try_alloc(large).unwrap();
        unsafe {
            p.as_ptr().write_bytes(37, size);
            local.deallocate(cached, large);
            let grown = local.try_realloc(p, small, target).unwrap();
            assert_eq!(grown, cached);
            assert_eq!(grown.as_ptr().add(size - 1).read(), 37);
            grown.as_ptr().add(target - 1).write(55);
            let shrunk = local.try_realloc(grown, large, size).unwrap();
            assert_eq!(shrunk, p);
            assert_eq!(shrunk.as_ptr().read(), 37);
            local.deallocate(shrunk, small);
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

#[test]
fn hot_bins_share_a_bounded_growth_budget_and_reopen_after_flush() {
    // Bins up to 64 KiB have one guaranteed entry, then share the rest.
    // Page-sized blocks and above stop at 256 KiB per list.
    let backing = Backing::default();
    let arena = Arena::new(&backing, 8 * SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    for _ in 0..2 {
        let mut extra = 1011 * 1024 - 4608;
        for size in [4096, 65536, 61440, 57344, 53248, 49152, 45056, 40960] {
            let l = Layout::from_size_align(size, 16).unwrap();
            let cap = 64.min(256 * 1024 / size).min(1 + extra / size);
            extra -= (cap - 1) * size;
            let batch: Vec<_> = (0..cap + 1).map(|_| local.try_alloc(l).unwrap()).collect();
            for &p in &batch {
                unsafe { local.deallocate(p, l) };
            }
            // The overflow block follows the normal return path. Only
            // the retained prefix comes back in private LIFO order.
            let mut reused = Vec::new();
            for &p in batch[..cap].iter().rev() {
                let next = local.try_alloc(l).unwrap();
                assert_eq!(next, p);
                reused.push(next);
            }
            for p in reused {
                unsafe { local.deallocate(p, l) };
            }
        }
        assert!(extra < 40960);
        local.flush();
        arena.collect();
        assert_eq!(arena.reserved(), 0);
    }
}

#[test]
fn large_bins_pay_for_first_slot_and_release_the_budget_on_flush() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 4 * SEGMENT_SIZE);
    let mut local = arena.local_buffered();
    for _ in 0..2 {
        let mut available = 1011 * 1024 - 4608;
        let mut expected = 0;
        for pages in (17..=32).rev() {
            let bytes = pages * 4096;
            let layout = Layout::from_size_align(bytes, 4096).unwrap();
            let p = local.try_alloc(layout).unwrap();
            unsafe { local.deallocate(p, layout) };
            if available >= bytes {
                available -= bytes;
                expected += bytes;
            }
        }
        assert!(available < 17 * 4096);
        assert_eq!(arena.collect(), 0);
        #[cfg(feature = "bench-internals")]
        assert_eq!(local.inspect_bins(|_| {}), (expected, expected));
        assert!(expected <= 1011 * 1024 - 4608);
        local.flush();
        arena.collect();
        assert_eq!(arena.reserved(), 0);
    }
}

#[test]
fn warm_bin_does_not_extend_a_deep_run_into_an_unrelated_segment() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE * 2);
    let layout = Layout::from_size_align(64, 16).unwrap();
    let mut local = arena.local_buffered();
    // Train the bin first so a check only at high water would miss this.
    let first: Vec<_> = (0..128).map(|_| local.try_alloc(layout).unwrap()).collect();
    for p in first {
        unsafe { local.deallocate(p, layout) }
    }
    let repeated: Vec<_> = (0..128).map(|_| local.try_alloc(layout).unwrap()).collect();
    for &p in &repeated[..64] {
        unsafe { local.deallocate(p, layout) }
    }
    let mut producer = arena.local();
    producer.set_locality(Some(1));
    let other: Vec<_> = (0..16)
        .map(|_| producer.try_alloc(layout).unwrap())
        .collect();
    drop(producer);
    assert_eq!(arena.reserved(), 2 * SEGMENT_SIZE);
    for p in other {
        unsafe { local.deallocate(p, layout) }
    }
    // The foreign batch must be publishable without flushing the hot local.
    let bytes = arena.collect();
    for &p in &repeated[64..] {
        unsafe { local.deallocate(p, layout) }
    }
    drop(local);
    arena.collect();
    assert_eq!(arena.reserved(), 0);
    assert_eq!(bytes, SEGMENT_SIZE);
}

// Cover the largest possible signed balance and both limits. Miri runs
// the shorter warm-bin test above, including the 64-entry transition.
#[cfg(not(miri))]
#[test]
fn dense_returns_are_reused_up_to_the_byte_limit() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 2 * SEGMENT_SIZE);
    for (size, limit) in [(16, 512), (512, 512), (1024, 64)] {
        let layout = Layout::from_size_align(size, 16).unwrap();
        let count = limit * 1024 / size;
        let mut local = arena.local_buffered();
        let entries: Vec<_> = (0..=count)
            .map(|_| local.try_alloc(layout).unwrap())
            .collect();
        for &p in &entries {
            unsafe { local.deallocate(p, layout) };
        }
        for _ in 0..2 {
            for &p in entries[..count].iter().rev() {
                assert_eq!(local.try_alloc(layout), Some(p));
            }
            for &p in &entries[..count] {
                unsafe { local.deallocate(p, layout) };
            }
        }
        local.flush();
        assert_eq!(arena.collect(), SEGMENT_SIZE);
    }
}

#[test]
fn reused_page_runs_can_grow_and_release_under_pressure() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    let mut local = arena.local_buffered().with_page_reserve();
    let layout = Layout::from_size_align(65536, 16).unwrap();
    for _ in 0..2 {
        let batch: Vec<_> = (0..8).map(|_| local.try_alloc(layout).unwrap()).collect();
        for &p in &batch {
            unsafe { local.deallocate(p, layout) };
        }
        let warmed: Vec<_> = (0..8).map(|_| local.try_alloc(layout).unwrap()).collect();
        assert!(warmed[..4].iter().eq(batch[..4].iter().rev()));
        for &p in &warmed {
            unsafe { local.deallocate(p, layout) };
        }
        let reused: Vec<_> = (0..8).map(|_| local.try_alloc(layout).unwrap()).collect();
        assert!(reused.iter().eq(warmed.iter().rev()));
        for p in reused {
            unsafe { local.deallocate(p, layout) };
        }
        assert_eq!(arena.collect(), 0);
        let direct = Layout::from_size_align(SEGMENT_SIZE, SEGMENT_SIZE).unwrap();
        let p = local.try_alloc(direct).unwrap();
        unsafe { local.deallocate(p, direct) };
        assert_eq!(arena.reserved(), 0);
    }
}

#[cfg(feature = "bench-internals")]
#[test]
fn page_reserve_requires_reuse_and_shares_one_budget_across_lengths() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, 8 * SEGMENT_SIZE);
    let mut local = arena.local_buffered().with_page_reserve();
    for _ in 0..2 {
        let mut previous = 0;
        for (size, limit) in [(65536, 24), (32768, 32), (16384, 16)] {
            // Re-enabling must not forgive earlier charges. The first
            // two lists use 1280 and 768 KiB beyond their base limits.
            local = local.with_page_reserve();
            let layout = Layout::from_size_align(size, 16).unwrap();
            for depth in [256 * 1024 / size, limit] {
                let batch: Vec<_> = (0..=limit)
                    .map(|_| local.try_alloc(layout).unwrap())
                    .collect();
                for p in batch {
                    unsafe { local.deallocate(p, layout) };
                }
                let expected = previous + depth * size;
                assert_eq!(local.inspect_bins(|_| {}), (expected, expected));
            }
            previous += limit * size;
        }
        local.set_locality(Some(1));
        assert_eq!(local.inspect_bins(|_| {}), (0, 0));
        local.set_locality(None);
        arena.collect();
        assert_eq!(arena.reserved(), 0);
    }
}

#[test]
fn small_bins_borrow_only_after_page_reuse_and_share_the_reserve() {
    // The first allocation after a batch pops the last retained block.
    fn wave(
        local: &mut bomalloc_core::BufferedLocal<'_, &Backing>,
        size: usize,
        count: usize,
        retained: usize,
    ) {
        let layout = Layout::from_size_align(size, 16).unwrap();
        let batch: Vec<_> = (0..count)
            .map(|_| local.try_alloc(layout).unwrap())
            .collect();
        for &p in &batch {
            unsafe { local.deallocate(p, layout) };
        }
        let head = local.try_alloc(layout).unwrap();
        assert_eq!(
            head,
            batch[retained - 1],
            "size {size}, expected {retained} slots"
        );
        unsafe { local.deallocate(head, layout) };
    }

    let backing = Backing::default();
    let arena = Arena::new(&backing, 8 * SEGMENT_SIZE);
    let mut local = arena.local_buffered().with_page_reserve();
    for check_bin_limits in [false, true] {
        // Beyond the guaranteed first slots, consume exactly 1006.5 KiB.
        for (size, count) in [
            (65536, 4),
            (32768, 8),
            (16384, 16),
            (8192, 32),
            (12288, 9),
            (3328, 3),
        ] {
            wave(&mut local, size, count, count);
        }
        wave(&mut local, 4096, 65, 1);
        // Draining and refilling the 64 KiB list charges 512 KiB of pages.
        wave(&mut local, 65536, 12, 12);
        if check_bin_limits {
            // Test the depth and byte limits independently, with credit left.
            wave(&mut local, 16, 65, 64);
            wave(&mut local, 4608, 57, 56);
        } else {
            // Borrow exactly 63 * 4096 + 2 * 2048 = 256 KiB.
            wave(&mut local, 4096, 65, 64);
            wave(&mut local, 2048, 4, 3);
            local = local.with_page_reserve();
            wave(&mut local, 16, 2, 1);
            // The remaining page charges are capped at 1280 + 512 KiB.
            wave(&mut local, 65536, 25, 24);
            wave(&mut local, 32768, 32, 24);
        }
        local.flush();
        arena.collect();
        assert_eq!(arena.reserved(), 0);
    }
}
