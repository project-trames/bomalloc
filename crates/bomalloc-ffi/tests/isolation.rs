//! An isolated process so address reuse and totals have no other heap users.
use bomalloc::BoGlobalAllocator as Rust;
use bomalloc_ffi::*;
use std::alloc::{GlobalAlloc, Layout};

#[test]
fn separate_arenas_and_caches() {
    assert_eq!((Rust.reserved(), bo_reserved_bytes()), (0, 0));
    unsafe {
        let layout = Layout::from_size_align(16, 16).unwrap();
        let mut pairs = Vec::with_capacity(2048);
        let mut first = 0;
        for i in 0..2048 {
            let r = Rust.alloc(layout);
            assert!(!r.is_null());
            if i == 0 {
                first = r.addr();
            }
            // All 2,048 starts in a Rust slice remain available. C alone
            // reserves the marker, even after issuing a whole slice.
            assert_eq!(r.addr(), first + i * 16);
            let c = bo_malloc(16);
            assert!(!c.is_null());
            assert_ne!(c.addr() % 4096, 16);
            assert_eq!(bo_malloc_usable_size(c), 16);
            pairs.push((r, c));
        }
        let other = Layout::from_size_align(96, 16).unwrap();
        let r = Rust.alloc(other);
        assert!(!r.is_null());
        Rust.dealloc(r, other);
        bo_thread_set_locality(7);
        bo_thread_set_automatic_collection(0);
        for &(_, p) in &pairs {
            bo_free(p);
        }
        bo_thread_flush();
        bo_collect();
        assert_eq!(bo_reserved_bytes(), 0);
        assert!(Rust.reserved() > 0);
        let reused = Rust.alloc(other);
        assert_eq!(r, reused);
        Rust.dealloc(reused, other);
        for (r, _) in pairs {
            Rust.dealloc(r, layout);
        }
        let p = bo_malloc(64);
        assert!(!p.is_null());
        Rust.collect();
        assert_eq!(Rust.reserved(), 0);
        assert!(bo_reserved_bytes() > 0);
        bo_free(p);
        bo_collect();
        assert_eq!(bo_reserved_bytes(), 0);
    }
}
