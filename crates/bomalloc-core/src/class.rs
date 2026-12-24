//! Layout classification must be identical at allocation and release.
use core::alloc::Layout;

use crate::{PAGE_SIZE, SEGMENT_SIZE, SLICE_SIZE};

pub(crate) const MIN: usize = 16;
const LINEAR: usize = 8;
const FIRST: usize = MIN * LINEAR;
pub(crate) const CLASSES: usize = LINEAR * (1 + (PAGE_SIZE / FIRST).ilog2() as usize);

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Class {
    pub index: usize,
    pub stride: usize,
}

// Round to the requested alignment before indexing. Every class step is
// a power of two, so rounding again to its stride preserves that alignment.
const TABLE: [Class; PAGE_SIZE / MIN] = {
    let mut classes = [Class {
        index: 0,
        stride: MIN,
    }; PAGE_SIZE / MIN];
    let mut i = 0;
    let mut stride = MIN;
    let mut index = 0;
    while i < classes.len() {
        if i * MIN >= stride {
            let band = if stride < FIRST {
                0
            } else {
                stride.ilog2() - FIRST.ilog2()
            };
            stride += MIN << band;
            index += 1;
        }
        classes[i] = Class { index, stride };
        i += 1;
    }
    assert!(index + 1 == CLASSES && stride == PAGE_SIZE);
    classes
};

// Total capacity of one object in every class.
pub(crate) const ONE_PER_CLASS: usize = {
    let mut sum = 0;
    let mut index = 0;
    while index < TABLE.len() {
        let stride = TABLE[index].stride;
        sum += stride;
        index = stride / MIN;
    }
    sum
};

impl Class {
    #[inline]
    fn new(size: usize, align: usize) -> Self {
        TABLE[((size - 1) | (align - 1)) / MIN]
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
        assert_eq!(sizes.iter().sum::<usize>(), ONE_PER_CLASS);
        assert_eq!(sizes[0], MIN);
        assert_eq!(sizes[CLASSES - 1], PAGE_SIZE);
        assert!(sizes.windows(2).all(|w| w[0] < w[1]));
    }
}
