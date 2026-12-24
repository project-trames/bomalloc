//! GlobalAlloc can receive a pointer derived from a reference covering
//! exactly the old object, even when a future user takes the full class.
use bomalloc::BoGlobalAllocator as Heap;
use std::alloc::{GlobalAlloc, Layout};

#[test]
fn returns_recover_the_backing_for_headers_links_and_larger_reuse() {
    for (size, capacity) in [
        (1, 16),
        (56, 64),
        (129, 144),
        (4097, 4608),
        (4609, 8192),
        (65537, 69632),
    ] {
        let l = Layout::from_size_align(size, 8).unwrap();
        let full = Layout::from_size_align(capacity, 8).unwrap();
        unsafe {
            let raw = Heap.alloc_zeroed(l);
            assert!(!raw.is_null());
            let view = std::slice::from_raw_parts_mut(raw, size);
            view[0] = 7;
            Heap.dealloc(view.as_mut_ptr(), l);
            let next = Heap.alloc(full);
            assert_eq!(next, raw);
            next.write_bytes(0x61, capacity);
            let view = std::slice::from_raw_parts_mut(next, capacity);
            assert_eq!(view[capacity - 1], 0x61);
            Heap.dealloc(view.as_mut_ptr(), full);
        }
    }
    Heap.collect();
    resize_can_extend_the_old_view_and_shrink_a_page_run();
    assert_eq!(Heap.reserved(), 0);
}

fn resize_can_extend_the_old_view_and_shrink_a_page_run() {
    for (size, new) in [(1, 16), (4097, 8192), (32769, 8192), (4096, 4097)] {
        let l = Layout::from_size_align(size, 16).unwrap();
        unsafe {
            let raw = Heap.alloc_zeroed(l);
            assert!(!raw.is_null());
            let view = std::slice::from_raw_parts_mut(raw, size);
            view[0] = 71;
            let next = Heap.realloc(view.as_mut_ptr(), l, new);
            assert!(!next.is_null());
            assert_eq!(next.read(), 71);
            next.add(new - 1).write(9);
            let resized = Layout::from_size_align(new, 16).unwrap();
            if new < size {
                // A reference to the shortened prefix cannot cover the tail.
                let short = std::slice::from_raw_parts_mut(next, new);
                let grown = Heap.realloc(short.as_mut_ptr(), resized, size);
                assert_eq!(grown, next);
                assert_eq!(grown.read(), 71);
                grown.add(size - 1).write(23);
                Heap.dealloc(grown, l);
            } else {
                Heap.dealloc(next, resized);
            }
        }
    }
    Heap.collect();
}
