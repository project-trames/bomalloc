use bomalloc::BoGlobalAllocator as Heap;
use std::alloc::{GlobalAlloc, Layout};
use std::thread;

const MIB: usize = 1 << 20;

#[test]
fn repeated_buffers_share_one_spare_and_preserve_capacity() {
    let large = Layout::from_size_align(24 * MIB, 16).unwrap();
    let small = Layout::from_size_align(17 * MIB + 7, 4096).unwrap();
    let full = large.size() + 4096;
    let cold = |layout| unsafe {
        let p = Heap.alloc(layout);
        assert!(!p.is_null());
        Heap.dealloc(p, layout);
    };
    // Isolated allocations must not leave a large spare behind.
    cold(large);
    assert_eq!(Heap.reserved(), 0);
    unsafe {
        let p = Heap.alloc(large);
        assert!(!p.is_null());
        p.write(7);
        p.add(small.size() - 1).write(9);
        Heap.dealloc(p, large);
        assert_eq!(Heap.reserved(), full);

        let q = Heap.alloc_zeroed(small);
        assert_eq!(p, q);
        assert_eq!(q.addr() % 4096, 0);
        assert_eq!(q.read(), 0);
        assert_eq!(q.add(small.size() - 1).read(), 0);
        q.write(17);
        let r = Heap.realloc(q, small, 32 * MIB);
        assert!(!r.is_null());
        assert_eq!(r.read(), 17);
        let grown = Layout::from_size_align(32 * MIB, 4096).unwrap();
        r.add(grown.size() - 1).write(13);
        // The old, smaller buffer occupies the only spare slot.
        assert_eq!(Heap.collect(), full);
        assert_eq!(r.add(grown.size() - 1).read(), 13);
        Heap.dealloc(r, grown);
    }
    assert_eq!(Heap.reserved(), 0);

    cold(large);
    cold(large);
    assert_eq!(Heap.reserved(), full);
    // A new segment for the ordinary heap ends this burst.
    cold(Layout::from_size_align(128, 16).unwrap());
    assert_eq!(Heap.reserved(), 2 * MIB);
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);

    cold(large);
    cold(large);
    cold(Layout::from_size_align(48 * MIB, 16).unwrap());
    assert_eq!(Heap.reserved(), 48 * MIB + 4096);
    assert_eq!(Heap.collect(), 48 * MIB + 4096);

    for l in [
        Layout::from_size_align(17 * MIB, 8192).unwrap(),
        Layout::from_size_align(64 * MIB + 1, 16).unwrap(),
    ] {
        cold(l);
        cold(l);
        assert_eq!(Heap.reserved(), 0);
    }
    // Exercise simultaneous take, return, eviction and collection. Each
    // thread uses distinct markers to detect any duplicated live mapping.
    thread::scope(|s| {
        for id in 1u8..=4 {
            s.spawn(move || {
                for i in 0..96 {
                    let n = 17 * MIB + (i % 3) * MIB;
                    let l = Layout::from_size_align(n, 16).unwrap();
                    unsafe {
                        let p = Heap.alloc(l);
                        assert!(!p.is_null());
                        p.write_volatile(id);
                        p.add(n - 1).write_volatile(!id);
                        if i % 13 == 0 {
                            Heap.collect();
                        }
                        thread::yield_now();
                        assert_eq!(p.read_volatile(), id);
                        assert_eq!(p.add(n - 1).read_volatile(), !id);
                        Heap.dealloc(p, l);
                    }
                }
            });
        }
    });
    assert!(Heap.reserved() <= 19 * MIB + 4096);
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
}
