use bomalloc::BoGlobalAllocator as Heap;
use std::alloc::{GlobalAlloc, Layout};
use std::thread;

#[test]
fn direct_cache_bounds_reuse_and_concurrent_trim() {
    const MIB: usize = 1 << 20;
    for size in [
        MIB + 1,
        2 * MIB,
        3 * MIB,
        4 * MIB,
        6 * MIB,
        8 * MIB,
        9 * MIB,
    ] {
        let l = Layout::from_size_align(size, 64).unwrap();
        unsafe {
            let a = Heap.alloc(l);
            let b = Heap.alloc(l);
            assert!(!a.is_null() && !b.is_null() && a != b);
            a.write(99);
            Heap.dealloc(a, l);
            Heap.dealloc(b, l);
            let c = Heap.alloc_zeroed(l);
            assert!(!c.is_null());
            if size <= 8 * MIB {
                assert_eq!(a, c);
            }
            assert_eq!(c.read(), 0);
            Heap.dealloc(c, l);
        }
    }
    assert_eq!(Heap.reserved(), 49 * MIB / 2);
    assert_eq!(Heap.collect(), 49 * MIB / 2);
    assert_eq!(Heap.reserved(), 0);
    thread::scope(|scope| {
        for id in 1..=4 {
            scope.spawn(move || {
                for i in 0..256 {
                    let l = Layout::from_size_align(MIB + 100 + i, 4096).unwrap();
                    unsafe {
                        let p = Heap.alloc(l);
                        assert!(!p.is_null());
                        p.write_volatile(id);
                        if i % 17 == 0 {
                            Heap.collect();
                        }
                        assert_eq!(p.read_volatile(), id);
                        Heap.dealloc(p, l);
                    }
                }
            });
        }
    });
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
}
