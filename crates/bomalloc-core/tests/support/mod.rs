use bomalloc_core::SegmentSource;
use std::alloc::{GlobalAlloc, Layout, System};
use std::collections::BTreeMap;
use std::ptr::NonNull;
use std::sync::Mutex;

#[derive(Default)]
pub struct Backing {
    outstanding: Mutex<BTreeMap<usize, Layout>>,
}

// SAFETY: requests are forwarded unchanged to System. The map verifies
// every return, including the exact layout and cross-context ownership.
unsafe impl SegmentSource for &Backing {
    fn acquire(&self, layout: Layout) -> Option<NonNull<u8>> {
        if layout.size() == 0 {
            return None;
        }
        let ptr = NonNull::new(unsafe { System.alloc(layout) })?;
        let prior = self
            .outstanding
            .lock()
            .unwrap()
            .insert(ptr.as_ptr().addr(), layout);
        assert!(prior.is_none());
        Some(ptr)
    }

    unsafe fn release(&self, ptr: NonNull<u8>, layout: Layout) {
        let original = self
            .outstanding
            .lock()
            .unwrap()
            .remove(&ptr.as_ptr().addr());
        assert_eq!(original, Some(layout));
        unsafe { System.dealloc(ptr.as_ptr(), layout) }
    }
}

impl Drop for Backing {
    fn drop(&mut self) {
        if !std::thread::panicking() {
            assert!(self.outstanding.get_mut().unwrap().is_empty());
        }
    }
}

// NonNull is deliberately !Send. This test wrapper transfers exclusive
// ownership of one allocation within a scoped thread group.
#[allow(dead_code)]
pub struct Owned(NonNull<u8>, Layout);
unsafe impl Send for Owned {}

#[allow(dead_code)]
impl Owned {
    pub fn new(ptr: NonNull<u8>, layout: Layout) -> Self {
        assert_eq!(ptr.as_ptr().addr() % layout.align(), 0);
        Self(ptr, layout)
    }

    pub fn into_parts(self) -> (NonNull<u8>, Layout) {
        (self.0, self.1)
    }
}
