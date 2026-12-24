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
        15 * MIB,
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
            assert_eq!(a, c);
            assert_eq!(c.read(), 0);
            Heap.dealloc(c, l);
        }
    }
    assert_eq!(Heap.reserved(), 63 * MIB / 2);
    assert_eq!(Heap.collect(), 63 * MIB / 2);
    assert_eq!(Heap.reserved(), 0);
    // One 16 MiB request per region. The ninth exceeds the region
    // limit and must remain independently live after the others retire.
    let l = Layout::from_size_align(16 * MIB, 16).unwrap();
    let mut live = Vec::new();
    for i in 0..9 {
        unsafe {
            let ptr = Heap.alloc(l);
            assert!(!ptr.is_null());
            ptr.write(i);
            ptr.add(l.size() - 1).write(!i);
            live.push(ptr);
        }
    }
    assert!(Heap.reserved() >= (252 + 16) * MIB);
    let direct = live.pop().unwrap();
    for (i, p) in live.into_iter().enumerate() {
        unsafe {
            assert_eq!(p.read(), i as u8);
            assert_eq!(p.add(l.size() - 1).read(), !(i as u8));
            Heap.dealloc(p, l);
        }
    }
    assert!(Heap.reserved() < 63 * MIB / 2 + 17 * MIB);
    unsafe {
        assert_eq!(direct.read(), 8);
        assert_eq!(direct.add(l.size() - 1).read(), !8);
        Heap.dealloc(direct, l);
    }
    assert!(Heap.reserved() <= 63 * MIB / 2);
    Heap.collect();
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
