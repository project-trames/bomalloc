//! The test process uses System. Each test owns its live C allocations.
use bomalloc_ffi::*;
use std::ptr::null_mut;

#[test]
fn writable_capacity_and_zeroing() {
    unsafe {
        for (n, cap) in [
            (0, 16),
            (1, 16),
            (17, 32),
            (25, 32),
            (4097, 4608),
            (4609, 8192),
            (131072, 131072),
            (131073, 131073),
        ] {
            let p = bo_malloc(n);
            assert!(!p.is_null());
            assert_eq!(bo_malloc_usable_size(p), cap);
            p.cast::<u8>().write_bytes(0x91, cap);
            assert!(bo_reallocarray(p, 2, usize::MAX).is_null());
            assert!(bo_realloc(p, usize::MAX).is_null());
            assert_eq!(bo_malloc_usable_size(p), cap);
            let q = bo_realloc(p, cap + 1);
            assert!(!q.is_null());
            assert_eq!(q.cast::<u8>().add(cap - 1).read(), 0x91);
            bo_free(q);
            let z = bo_calloc(1, n);
            assert!(!z.is_null());
            assert_eq!(bo_malloc_usable_size(z), cap);
            assert_eq!(
                std::slice::from_raw_parts(z.cast::<u8>(), cap),
                vec![0u8; cap]
            );
            bo_free(z);
        }
    }
}

#[test]
fn alignment_survives_moves_and_direct_boundaries() {
    unsafe {
        for a in [16, 32, 4096, 8192, 32768, 65536] {
            let mut p = null_mut();
            assert_eq!(bo_posix_memalign(&mut p, a, 63), 0);
            assert!(!p.is_null());
            p.cast::<u8>().write(41);
            for n in [
                4097, 8193, 131072, 131073, 1048560, 1048561, 1048577, 131073, 4096, 63,
            ] {
                let end = bo_malloc_usable_size(p).min(n) - 1;
                p.cast::<u8>().add(end).write(53);
                p = bo_realloc(p, n);
                assert!(!p.is_null());
                assert_eq!(p.addr() % a, 0);
                assert!(bo_malloc_usable_size(p) >= n);
                assert_eq!(p.cast::<u8>().read(), 41);
                assert_eq!(p.cast::<u8>().add(end).read(), 53);
            }
            assert!(bo_realloc(p, 0).is_null());
        }
    }
}
