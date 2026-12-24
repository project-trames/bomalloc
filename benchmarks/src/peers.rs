//! Benchmark-only bindings to the named APIs. Neither library replaces libc.
use std::alloc::{GlobalAlloc, Layout};
use std::ffi::c_void;

unsafe extern "C" {
    pub fn sn_malloc(size: usize) -> *mut c_void;
    pub fn sn_free(p: *mut c_void);
    pub fn sn_realloc(p: *mut c_void, size: usize) -> *mut c_void;
    pub fn sn_malloc_usable_size(p: *mut c_void) -> usize;
    pub fn sn_collect();
    fn sn_rust_alloc(align: usize, size: usize) -> *mut u8;
    fn sn_rust_alloc_zeroed(align: usize, size: usize) -> *mut u8;
    fn sn_rust_dealloc(p: *mut u8, align: usize, size: usize);
    fn sn_rust_realloc(p: *mut u8, align: usize, old: usize, size: usize) -> *mut u8;

    pub fn rpmalloc(size: usize) -> *mut c_void;
    pub fn rpfree(p: *mut c_void);
    pub fn rprealloc(p: *mut c_void, size: usize) -> *mut c_void;
    pub fn rpmalloc_usable_size(p: *mut c_void) -> usize;
    pub fn rpmalloc_thread_collect();
    fn rpzalloc(size: usize) -> *mut c_void;
    fn rpaligned_alloc(align: usize, size: usize) -> *mut c_void;
    fn rpaligned_zalloc(align: usize, size: usize) -> *mut c_void;
    fn rpaligned_realloc(
        p: *mut c_void,
        align: usize,
        size: usize,
        old: usize,
        flags: u32,
    ) -> *mut c_void;
}

#[derive(Clone, Copy)]
pub struct Sn;

// SAFETY: upstream's Rust shim takes alignment first and receives the
// original size for every sized free and resize.
unsafe impl GlobalAlloc for Sn {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        unsafe { sn_rust_alloc(l.align(), l.size()) }
    }
    unsafe fn alloc_zeroed(&self, l: Layout) -> *mut u8 {
        unsafe { sn_rust_alloc_zeroed(l.align(), l.size()) }
    }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        unsafe { sn_rust_dealloc(p, l.align(), l.size()) }
    }
    unsafe fn realloc(&self, p: *mut u8, l: Layout, n: usize) -> *mut u8 {
        unsafe { sn_rust_realloc(p, l.align(), l.size(), n) }
    }
}

#[derive(Clone, Copy)]
pub struct Rp;

// SAFETY: rpmalloc 2 initializes lazily and registers native thread-exit
// callbacks. Its ordinary blocks have 16-byte alignment. The aligned API
// rejects unsupported alignments. Zero flags permit moving and copying.
unsafe impl GlobalAlloc for Rp {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        unsafe {
            if l.align() <= 16 {
                rpmalloc(l.size())
            } else {
                rpaligned_alloc(l.align(), l.size())
            }
        }
        .cast()
    }
    unsafe fn alloc_zeroed(&self, l: Layout) -> *mut u8 {
        unsafe {
            if l.align() <= 16 {
                rpzalloc(l.size())
            } else {
                rpaligned_zalloc(l.align(), l.size())
            }
        }
        .cast()
    }
    unsafe fn dealloc(&self, p: *mut u8, _: Layout) {
        unsafe { rpfree(p.cast()) }
    }
    unsafe fn realloc(&self, p: *mut u8, l: Layout, n: usize) -> *mut u8 {
        unsafe {
            if l.align() <= 16 {
                rprealloc(p.cast(), n)
            } else {
                rpaligned_realloc(p.cast(), l.align(), n, l.size(), 0)
            }
        }
        .cast()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn layouts(a: impl GlobalAlloc + Send + Copy + 'static) {
        for alignment in [1, 16, 64, 4096, 65536] {
            let l = Layout::from_size_align(257, alignment).unwrap();
            unsafe {
                let p = a.alloc_zeroed(l);
                assert!(!p.is_null() && p.addr().is_multiple_of(alignment));
                assert!(
                    std::slice::from_raw_parts(p, l.size())
                        .iter()
                        .all(|&v| v == 0)
                );
                p.write_bytes(71, l.size());
                let q = a.realloc(p, l, 8193);
                assert!(!q.is_null() && q.addr().is_multiple_of(alignment));
                assert!(
                    std::slice::from_raw_parts(q, l.size())
                        .iter()
                        .all(|&v| v == 71)
                );
                let address = q.expose_provenance();
                std::thread::spawn(move || {
                    a.dealloc(
                        std::ptr::with_exposed_provenance_mut(address),
                        Layout::from_size_align(8193, alignment).unwrap(),
                    );
                })
                .join()
                .unwrap();
            }
        }
    }

    #[test]
    fn rust_layouts_and_remote_frees() {
        layouts(Sn);
        layouts(Rp);
    }
}
