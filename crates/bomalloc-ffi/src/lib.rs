#![deny(unsafe_op_in_unsafe_fn)]
//! C ABI with a dedicated heap. Only the originating bo_* instance may
//! resize or free its pointers. The Rust allocator keeps its own Layout.

use bomalloc::ffi::{self as heap, ALIGN, Heap, LIMIT, PAGE, SEGMENT, SLICE, SMALL};
use std::alloc::{GlobalAlloc, Layout};
use std::ffi::c_void;
use std::ptr::null_mut;

const PREFIX: u8 = u8::MAX;
const _: () = assert!(size_of::<Prefix>() <= ALIGN);

#[derive(Clone, Copy)]
#[repr(C)]
struct Prefix {
    size: usize,
    align: usize,
}

// Direct mappings need a recognizable address before any segment access.
// Ordinary large blocks start at page + ALIGN. For over-aligned direct
// mappings use the offset range reserved for slice zero in pooled segments.
// Pooled over-aligned blocks carry a PREFIX tag at each page of the run.
impl Prefix {
    fn backing(self) -> Option<(Layout, usize)> {
        let n = self.size.max(1);
        let mut align = self.align;
        let mut offset = align;
        if align == ALIGN {
            align = PAGE;
        } else if n.checked_add(align)? > SEGMENT / 2 {
            align = align.max(SEGMENT);
            if offset >= SLICE {
                offset = align;
            }
        }
        let layout = Layout::from_size_align(n.checked_add(offset)?, align).ok()?;
        Some((layout, offset))
    }

    unsafe fn finish(self, raw: *mut u8, offset: usize) -> *mut c_void {
        if raw.is_null() {
            return null_mut();
        }
        unsafe {
            let user = raw.add(offset);
            user.cast::<Self>().sub(1).write(self);
            user.cast()
        }
    }

    unsafe fn read(user: *mut c_void) -> Self {
        unsafe { user.cast::<Self>().sub(1).read() }
    }
}

#[inline(always)]
fn buffered(size: usize, align: usize) -> bool {
    align <= PAGE && size <= LIMIT
}

#[inline(always)]
// SAFETY: user is live in this instance. Neither reserved offset can
// be returned by a prefixless allocation.
unsafe fn key(user: *mut c_void) -> u8 {
    if (user.addr() & (SEGMENT - 1)) < SLICE || user.addr() % PAGE == ALIGN {
        return PREFIX;
    }
    // Every other live user pointer is in pooled storage.
    unsafe { heap::key(user.cast()) }
}

// Explicitly aligned blocks in a small slice share its strongest required
// alignment. All members of a bin have a stride divisible by that value.
// A whole page run records its own alignment in the second page's cell.
#[inline]
unsafe fn remember(p: *mut u8, layout: Layout) {
    if !p.is_null() && layout.align() > ALIGN {
        let pages = ((layout.size() - 1) | (layout.align() - 1)) >= SMALL;
        unsafe { heap::alignment(p, pages, Some(layout.align())) };
    }
}

unsafe fn describe(user: *mut c_void, k: u8) -> Prefix {
    if k == PREFIX {
        unsafe { Prefix::read(user) }
    } else {
        let size = heap::capacity(k);
        let align = unsafe { heap::alignment(user.cast(), size > SMALL, None) };
        Prefix { size, align }
    }
}

#[inline(always)]
fn allocate(size: usize, alignment: usize, zero: bool) -> *mut c_void {
    let align = alignment.max(ALIGN);
    if buffered(size, align) {
        // The arena grants the entire class to a live block. Use the arena
        // entry directly; never pass a fabricated layout to GlobalAlloc.
        let l = unsafe { Layout::from_size_align_unchecked(size.max(1), align) };
        let p = heap::allocate(l);
        // SAFETY: the live bin grants its whole capacity, including padding.
        unsafe {
            remember(p, l);
            if zero && !p.is_null() {
                p.write_bytes(0, heap::capacity(heap::key(p)));
            }
        }
        return p.cast();
    }
    if align == ALIGN && !zero {
        let Some(len) = size.checked_add(ALIGN) else {
            return null_mut();
        };
        let Ok(l) = Layout::from_size_align(len, PAGE) else {
            return null_mut();
        };
        return unsafe { Prefix { size, align }.finish(Heap.alloc(l), ALIGN) };
    }
    allocate_other(Prefix { size, align }, zero)
}

#[inline(never)]
fn allocate_other(info: Prefix, zero: bool) -> *mut c_void {
    let Some((layout, offset)) = info.backing() else {
        return null_mut();
    };
    unsafe {
        let p = if zero {
            Heap.alloc_zeroed(layout)
        } else {
            Heap.alloc(layout)
        };
        info.finish(p, offset)
    }
}

#[inline(never)]
unsafe fn free_other(user: *mut c_void) {
    unsafe {
        let old = Prefix::read(user);
        let (layout, offset) = old.backing().unwrap();
        Heap.dealloc(user.cast::<u8>().sub(offset), layout);
    }
}

// SAFETY: the caller owns the live block exclusively. Only change tags
// after successful growth, and keep the old block on allocation failure.
unsafe fn resize(user: *mut c_void, size: usize) -> *mut c_void {
    unsafe {
        let k = key(user);
        if k != PREFIX && size > SMALL && size <= LIMIT {
            let cap = heap::capacity(k);
            if cap > SMALL {
                if size <= cap && size > cap / 2 {
                    return user;
                }
                if heap::resize_pages(user.cast(), cap, size) {
                    return user;
                }
            }
        }
        let old = describe(user, k);
        let new = Prefix { size, ..old };
        // Keep moderate shrinks. For larger reductions try a smaller
        // class, but never discard the inferred alignment guarantee.
        if k != PREFIX && size <= old.size && (size > old.size / 2 || old.size == old.align) {
            return user;
        }
        if k != PREFIX && buffered(size, old.align) {
            let l = Layout::from_size_align_unchecked(size, old.align);
            let p = heap::move_block(user.cast(), k, l);
            remember(p, l);
            return p.cast();
        }
        if k == PREFIX && !buffered(size, old.align) {
            let (a, from) = old.backing().unwrap();
            let Some((b, to)) = new.backing() else {
                return null_mut();
            };
            if from == to && a.align() == b.align() {
                let raw = user.cast::<u8>().sub(from);
                return new.finish(Heap.realloc(raw, a, b.size()), to);
            }
        }
        let p = allocate(size, old.align, false);
        if !p.is_null() {
            std::ptr::copy_nonoverlapping(user.cast::<u8>(), p.cast(), old.size.min(size));
            bo_free(user);
        }
        p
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
    unsafe {
        let k = key(user);
        if k == PREFIX {
            if user.addr() % PAGE == ALIGN {
                let n = Prefix::read(user).size;
                let layout = Layout::from_size_align_unchecked(n + ALIGN, PAGE);
                Heap.dealloc(user.cast::<u8>().sub(ALIGN), layout);
            } else {
                free_other(user);
            }
        } else {
            heap::release(user.cast(), k);
        }
    }
}

/// # Safety
/// Pass null or a live bo_* allocation that stays live through this call.
/// Returns writable capacity, which may exceed the requested size.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn bo_malloc_usable_size(user: *mut c_void) -> usize {
    if user.is_null() {
        0
    } else {
        unsafe {
            let k = key(user);
            if k == PREFIX {
                Prefix::read(user).size
            } else {
                heap::capacity(k)
            }
        }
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
    unsafe { resize(user, size) }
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
