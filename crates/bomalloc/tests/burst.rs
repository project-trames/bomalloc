use bomalloc::BoGlobalAllocator as Heap;
use std::alloc::{GlobalAlloc, Layout};

#[test]
fn free_bursts_release_segments_without_a_timer() {
    let l = Layout::from_size_align(4096, 16).unwrap();
    for active in [false, true] {
        Heap.set_thread_automatic_collection(active);
        let mut blocks = Vec::new();
        for _ in 0..4096 {
            let p = unsafe { Heap.alloc(l) };
            assert!(!p.is_null());
            unsafe { p.write(0x77) };
            blocks.push(p);
        }
        let full = Heap.reserved();
        let pin = blocks.remove(0);
        for p in blocks {
            unsafe { Heap.dealloc(p, l) };
        }
        if active {
            assert!(Heap.reserved() < full);
        } else {
            assert_eq!(Heap.reserved(), full);
        }
        unsafe {
            assert_eq!(pin.read(), 0x77);
            Heap.dealloc(pin, l);
        }
        Heap.collect();
        assert_eq!(Heap.reserved(), 0);
    }
}
