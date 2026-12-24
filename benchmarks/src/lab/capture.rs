//! Capture one SQLite workload outside the replay timer. The callbacks use
//! the real bo_* family, including its exact requested-size semantics.
use super::Op;
use bomalloc_ffi as bo;
use std::cell::RefCell;
use std::collections::HashMap;
use std::ffi::{c_int, c_void};
use std::ptr::null_mut;

#[derive(Default)]
struct Trace {
    live: HashMap<usize, u16>,
    free: Vec<u16>,
    ops: Vec<Op>,
}

thread_local! {
    static TRACE: RefCell<Trace> = RefCell::default();
}

unsafe extern "C" fn alloc(n: c_int) -> *mut c_void {
    if n <= 0 {
        return null_mut();
    }
    let p = bo::bo_malloc(n as usize);
    assert!(!p.is_null());
    TRACE.with_borrow_mut(|t| {
        let id = t
            .free
            .pop()
            .unwrap_or_else(|| t.live.len().try_into().unwrap());
        assert!(t.live.insert(p.addr(), id).is_none());
        t.ops.push(Op::Put(id, n as u32));
    });
    p
}

unsafe extern "C" fn release(p: *mut c_void) {
    if !p.is_null() {
        TRACE.with_borrow_mut(|t| {
            let id = t.live.remove(&p.addr()).unwrap();
            t.ops.push(Op::Free(id));
            t.free.push(id);
        });
    }
    // SAFETY: SQLite returns pointers to this same allocation family.
    unsafe { bo::bo_free(p) }
}

unsafe extern "C" fn resize(p: *mut c_void, n: c_int) -> *mut c_void {
    if n <= 0 {
        return null_mut();
    }
    if p.is_null() {
        return unsafe { alloc(n) };
    }
    let old = p.addr();
    // SAFETY: SQLite transfers exclusive access until reallocation completes.
    let next = unsafe { bo::bo_realloc(p, n as usize) };
    assert!(!next.is_null());
    TRACE.with_borrow_mut(|t| {
        let id = t.live.remove(&old).unwrap();
        assert!(t.live.insert(next.addr(), id).is_none());
        t.ops.push(Op::Resize(id, n as u32));
    });
    next
}

unsafe extern "C" fn size(p: *mut c_void) -> c_int {
    if p.is_null() {
        return 0;
    }
    TRACE.with_borrow_mut(|t| t.ops.push(Op::Size(t.live[&p.addr()])));
    // SAFETY: SQLite retains a live bo_* pointer for this query.
    unsafe { bo::bo_malloc_usable_size(p) }.min(c_int::MAX as usize) as c_int
}

pub(super) fn record() -> (Vec<Op>, usize, u64) {
    let mut api = crate::sqlite::methods("bo");
    api.xMalloc = Some(alloc);
    api.xFree = Some(release);
    api.xRealloc = Some(resize);
    api.xSize = Some(size);
    let (_, checksum) = crate::sqlite::sqlite(api, 1);
    let trace = TRACE.take();
    assert!(trace.live.is_empty());
    // Replay begins without any of the captured mappings or local leases.
    bo::bo_collect();
    assert_eq!(bo::bo_reserved_bytes(), 0);
    (trace.ops, trace.free.len(), checksum)
}
