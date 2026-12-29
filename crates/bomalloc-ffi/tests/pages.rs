use bomalloc_ffi::*;
use std::ptr::null_mut;

#[test]
fn page_metadata_follows_the_live_run() {
    unsafe {
        let mut p = null_mut();
        assert_eq!(bo_posix_memalign(&mut p, 4096, 131072), 0);
        assert!(!p.is_null());
        p.cast::<u8>().add(8191).write(92);
        for size in [8192, 32768, 8192, 131072, 32768] {
            let q = bo_realloc(p, size);
            assert_eq!(q, p);
            assert_eq!(bo_malloc_usable_size(q), size);
            assert_eq!(q.cast::<u8>().add(8191).read(), 92);
            p = q;
        }
        let q = bo_realloc(p, 63);
        assert!(!q.is_null());
        assert_eq!(q.addr() % 4096, 0);
        bo_free(q);
        bo_collect();
        assert_eq!(bo_reserved_bytes(), 0);

        // Page runs are issued from the high end of a segment. Keep the
        // upper one live to make in-place growth impossible for the lower.
        let upper = bo_malloc(8192);
        let lower = bo_malloc(8192);
        assert!(!upper.is_null() && !lower.is_null());
        assert_eq!(lower.addr() + 8192, upper.addr());
        upper.cast::<u8>().write(21);
        lower.cast::<u8>().add(8191).write(77);
        let moved = bo_realloc(lower, 16384);
        assert!(!moved.is_null() && moved != lower);
        assert_eq!(bo_malloc_usable_size(moved), 16384);
        assert_eq!(moved.cast::<u8>().add(8191).read(), 77);
        assert_eq!(upper.cast::<u8>().read(), 21);
        bo_free(upper);
        bo_free(moved);
        bo_collect();
        assert_eq!(bo_reserved_bytes(), 0);
    }
}
