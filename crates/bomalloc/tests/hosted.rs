use bomalloc::{BoGlobalAllocator as Heap, OsSource, SegmentSource};
use std::alloc::{GlobalAlloc, Layout};
use std::sync::atomic::{AtomicBool, Ordering};

#[test]
fn aligned_os_mappings_and_tls_teardown() {
    for align in [1, 16, 4096, 16384, 65536, 2097152, 4194304] {
        for size in [1, 4097, 2097152, 2097153] {
            let l = Layout::from_size_align(size, align).unwrap();
            let ptr = OsSource.acquire(l).unwrap();
            assert_eq!(ptr.as_ptr().addr() % align, 0);
            unsafe {
                ptr.as_ptr().write(55);
                ptr.as_ptr().add(size - 1).write(99);
                OsSource.release(ptr, l);
            }
        }
    }

    static DONE: AtomicBool = AtomicBool::new(false);
    struct Late;
    impl Drop for Late {
        fn drop(&mut self) {
            let l = Layout::new::<u64>();
            unsafe {
                let p = Heap.alloc_zeroed(l);
                assert!(!p.is_null());
                assert_eq!(p.cast::<u64>().read(), 0);
                Heap.dealloc(p, l);
            }
            DONE.store(true, Ordering::Release);
        }
    }
    thread_local! { static LATE: Late = const { Late }; }
    std::thread::spawn(|| {
        LATE.with(|_| {});
        let l = Layout::from_size_align(2000, 16).unwrap();
        unsafe {
            let ptr = Heap.alloc(l);
            assert!(!ptr.is_null());
            Heap.dealloc(ptr, l);
        }
    })
    .join()
    .unwrap();
    assert!(DONE.load(Ordering::Acquire));
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
}
