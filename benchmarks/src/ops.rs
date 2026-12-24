//! Allocation traffic only. Bookkeeping structures live on Rust's system heap.
use std::alloc::{GlobalAlloc, Layout};
use std::hint::black_box;
use std::ptr::NonNull;

pub trait Alloc: GlobalAlloc + Copy + Sync + Send + 'static {}
impl<A: GlobalAlloc + Copy + Sync + Send + 'static> Alloc for A {}

pub struct Block {
    ptr: NonNull<u8>,
    layout: Layout,
}

// SAFETY: ownership is transferred, never shared. GlobalAlloc supports
// returning a live allocation on a different thread.
unsafe impl Send for Block {}

impl Block {
    #[inline(always)]
    pub fn new(a: impl Alloc, size: usize, align: usize) -> Self {
        let layout = Layout::from_size_align(size, align).unwrap();
        // SAFETY: every workload uses nonzero sizes.
        let ptr = NonNull::new(unsafe { a.alloc(layout) }).expect("allocation failed");
        assert_eq!(ptr.as_ptr().addr() & (align - 1), 0);
        Self { ptr, layout }
    }

    #[inline(always)]
    pub fn touch(&self) {
        let p = black_box(self.ptr.as_ptr());
        // SAFETY: every block has at least one byte.
        unsafe {
            p.write_volatile(17);
            p.add(self.layout.size() - 1).write_volatile(17);
        }
    }

    pub fn verify(&self) {
        let p = self.ptr.as_ptr();
        // SAFETY: touch initialized these bytes before the trim exercise.
        unsafe {
            assert_eq!(p.read_volatile(), 17);
            assert_eq!(p.add(self.layout.size() - 1).read_volatile(), 17);
        }
    }

    pub fn touch_pages(&self) {
        for offset in (0..self.layout.size()).step_by(4096) {
            unsafe { self.ptr.as_ptr().add(offset).write_volatile(1) };
        }
    }

    pub fn resize(&mut self, a: impl Alloc, size: usize) {
        let next = Layout::from_size_align(size, self.layout.align()).unwrap();
        let p = unsafe { a.realloc(self.ptr.as_ptr(), self.layout, size) };
        self.ptr = NonNull::new(p).expect("realloc failed");
        self.layout = next;
        assert_eq!(unsafe { p.read_volatile() }, 17);
    }

    #[inline(always)]
    pub fn free(self, a: impl Alloc) {
        // SAFETY: always the same allocator, pointer, and original layout.
        unsafe { a.dealloc(self.ptr.as_ptr(), self.layout) };
    }
}

#[inline(always)]
pub fn zero(a: impl Alloc, size: usize) {
    let layout = Layout::from_size_align(size, 16).unwrap();
    // SAFETY: nonzero layout, returned to the same allocator below.
    unsafe {
        let p = black_box(a.alloc_zeroed(layout));
        assert!(!p.is_null());
        for i in (0..size).step_by(4096) {
            assert_eq!(p.add(i).read_volatile(), 0);
            p.add(i).write_volatile(1);
        }
        a.dealloc(p, layout);
    }
}
