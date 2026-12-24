//! Layout classification must be identical at allocation and release.
use core::alloc::Layout;

use crate::{PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE};

const MIN: usize = 16;
const LINEAR: usize = 8;
const FIRST: usize = MIN * LINEAR;
pub(crate) const CLASSES: usize = LINEAR * (1 + (PAGE_SIZE / FIRST).ilog2() as usize);

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Class {
    pub index: usize,
    pub stride: usize,
}

impl Class {
    #[inline]
    fn new(size: usize, align: usize) -> Self {
        // After eight linear classes use eight equal steps per doubling.
        // The maximum of two powers of two satisfies both constraints.
        let band = (size - 1).max(FIRST).ilog2() - FIRST.ilog2();
        let step = MIN << band;
        let stride = size.next_multiple_of(align.max(step));
        let band = (stride - 1).max(FIRST).ilog2() - FIRST.ilog2();
        let unit = MIN << band;
        let index = band as usize * LINEAR + stride / unit - 1;
        Self { index, stride }
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Route {
    Small(Class),
    Pages { count: usize, align: usize },
    Direct,
}

#[inline]
pub(crate) fn route(layout: Layout) -> Route {
    let size = layout.size().max(1);
    if size <= PAGE_SIZE && layout.align() <= PAGE_SIZE {
        Route::Small(Class::new(size, layout.align()))
    } else if size <= SEGMENT_SIZE / 2 && layout.align() <= SEGMENT_SIZE / 2 {
        Route::Pages {
            count: size.div_ceil(PAGE_SIZE),
            align: (layout.align() / PAGE_SIZE).max(1),
        }
    } else {
        Route::Direct
    }
}

const _: () = assert!(SLICE_SIZE % PAGE_SIZE == 0 && PAGE_SIZE == 4096);

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn classes_are_dense_and_never_mix_strides() {
        let mut sizes = [0; CLASSES];
        for size in 1..=PAGE_SIZE {
            for shift in 0..=PAGE_SIZE.ilog2() {
                let align = 1 << shift;
                let Class { index, stride } = Class::new(size, align);
                assert!(stride >= size && stride <= PAGE_SIZE);
                assert_eq!(stride % align, 0);
                let prior = &mut sizes[index];
                assert!(*prior == 0 || *prior == stride);
                *prior = stride;
                if size >= FIRST && align <= MIN {
                    assert!(stride * 8 <= size * 9);
                }
            }
        }
        assert_eq!(sizes[0], MIN);
        assert_eq!(sizes[CLASSES - 1], PAGE_SIZE);
        assert!(sizes.windows(2).all(|w| w[0] < w[1]));
    }
}
