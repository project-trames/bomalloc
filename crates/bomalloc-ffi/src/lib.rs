#![deny(unsafe_op_in_unsafe_fn)]
//! Explicit C ABI. Pointers are interchangeable only among these bo_* calls.
//! The prefix is private to C. Rust supplies its own Layout.

use bomalloc::BoGlobalAllocator as Heap;
use std::alloc::{GlobalAlloc, Layout};
use std::ffi::c_void;
use std::ptr::null_mut;

#[derive(Clone, Copy)]
#[repr(C)]
struct Prefix {
    size: usize,
    align: usize,
}

const ALIGN: usize = 16;
const _: () = assert!(size_of::<Prefix>() <= ALIGN);

impl Prefix {
    fn layout(self) -> Option<Layout> {
        Layout::from_size_align(self.align.checked_add(self.size.max(1))?, self.align).ok()
    }

    // SAFETY: the prefix was read from a live allocation. All arithmetic
    // and alignment checks were completed before publishing the pointer.
    #[inline]
    unsafe fn original_layout(self) -> Layout {
        unsafe { Layout::from_size_align_unchecked(self.align + self.size.max(1), self.align) }
    }

    // SAFETY: user is an original live pointer returned by this library.
    unsafe fn read(user: *mut c_void) -> Self {
        unsafe { user.cast::<Self>().sub(1).read() }
    }

    // SAFETY: raw is null or an exclusive allocation of self.layout().
    unsafe fn finish(self, raw: *mut u8) -> *mut c_void {
        if raw.is_null() {
            return null_mut();
        }
        // The initial alignment-sized area includes the two-word prefix.
        unsafe {
            let user = raw.add(self.align);
            user.cast::<Self>().sub(1).write(self);
            user.cast()
        }
    }
}

#[inline(always)]
fn allocate(size: usize, alignment: usize, zero: bool) -> *mut c_void {
    let prefix = Prefix {
        size,
        align: alignment.max(ALIGN),
    };
    let Some(layout) = prefix.layout() else {
        return null_mut();
    };
    // SAFETY: nonzero layout with enough space for prefix and payload.
    unsafe {
        let raw = if zero {
            Heap.alloc_zeroed(layout)
        } else {
            Heap.alloc(layout)
        };
        prefix.finish(raw)
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_allocator_abi_version() -> u32 {
    2
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_allocator_initialize() -> i32 {
    // The arena is static and thread-local caches initialize lazily.
    0
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_malloc(size: usize) -> *mut c_void {
    allocate(size, ALIGN, false)
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_calloc(count: usize, size: usize) -> *mut c_void {
    count
        .checked_mul(size)
        .map_or(null_mut(), |n| allocate(n, ALIGN, true))
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_aligned_alloc(alignment: usize, size: usize) -> *mut c_void {
    if !alignment.is_power_of_two() || size % alignment != 0 {
        return null_mut();
    }
    allocate(size, alignment, false)
}

/// # Safety
/// Output must point to writable pointer storage. Errors leave it untouched.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_posix_memalign(
    output: *mut *mut c_void,
    alignment: usize,
    size: usize,
) -> i32 {
    if output.is_null() || !alignment.is_power_of_two() || alignment < size_of::<usize>() {
        return 22;
    }
    let result = allocate(size, alignment, false);
    if result.is_null() {
        return 12;
    }
    unsafe { output.write(result) };
    0
}

/// # Safety
/// Pass null or an exclusively owned live bo_* allocation.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_free(user: *mut c_void) {
    if user.is_null() {
        return;
    }
    // SAFETY: a live prefix was constructed from a valid layout.
    unsafe {
        let prefix = Prefix::read(user);
        let raw = user.cast::<u8>().sub(prefix.align);
        Heap.dealloc(raw, prefix.original_layout());
    }
}

/// # Safety
/// Pass null or a live bo_* allocation that stays live through this call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_malloc_usable_size(user: *mut c_void) -> usize {
    if user.is_null() {
        0
    } else {
        unsafe { Prefix::read(user) }.size
    }
}

/// # Safety
/// Pass null or an exclusively owned live bo_* allocation.
/// Nonzero-size failure preserves the original allocation.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_realloc(user: *mut c_void, size: usize) -> *mut c_void {
    if user.is_null() {
        return bo_malloc(size);
    }
    if size == 0 {
        unsafe { bo_free(user) };
        return null_mut();
    }
    // SAFETY: the prefix and its padding use the same offset before and after resize.
    unsafe {
        let old = Prefix::read(user);
        let new = Prefix { size, ..old };
        let Some(layout) = new.layout() else {
            return null_mut();
        };
        let raw = user.cast::<u8>().sub(old.align);
        new.finish(Heap.realloc(raw, old.original_layout(), layout.size()))
    }
}

/// # Safety
/// Same contract as [`bo_realloc`]. Overflow preserves the original allocation.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_reallocarray(
    user: *mut c_void,
    count: usize,
    size: usize,
) -> *mut c_void {
    let Some(length) = count.checked_mul(size) else {
        return null_mut();
    };
    unsafe { bo_realloc(user, length) }
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_thread_set_automatic_collection(enabled: i32) {
    Heap.set_thread_automatic_collection(enabled != 0);
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_thread_set_locality(domain: i32) {
    Heap.set_thread_locality(u32::try_from(domain).ok());
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_thread_flush() {
    Heap.flush()
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_collect() -> usize {
    Heap.collect()
}

#[unsafe(no_mangle)]
pub extern "C" fn bo_reserved_bytes() -> usize {
    Heap.reserved()
}
