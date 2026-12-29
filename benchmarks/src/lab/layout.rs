//! Same lengths, lifetimes, payload accesses and alignment on all three paths.
mod capture;
use bomalloc::BoGlobalAllocator as Heap;
use bomalloc_ffi as bo;
use serde_json::{Value, json};
use std::alloc::{GlobalAlloc, Layout};
use std::ffi::c_void;
use std::hint::black_box;
use std::ptr::null_mut;
use std::time::Instant;

const RAW: u8 = 0;
const PAD: u8 = 1;
const ABI: u8 = 2;
const ALIGN: usize = 16;
const MIXED: [u32; 8] = [16, 25, 40, 65, 120, 512, 4096, 8192];

#[derive(Clone, Copy)]
enum Op {
    Put(u16, u32),
    Free(u16),
    Size(u16),
    Resize(u16, u32),
}

#[derive(Clone, Copy)]
struct Block {
    p: *mut u8,
    n: usize,
}
const EMPTY: Block = Block {
    p: null_mut(),
    n: 0,
};

fn extra<const MODE: u8>() -> usize {
    if MODE == PAD { ALIGN } else { 0 }
}

fn layout<const MODE: u8>(n: usize) -> Layout {
    Layout::from_size_align(n + extra::<MODE>(), ALIGN).unwrap()
}

// Resolve the ABI through opaque entry points, just as a C client would.
// The other two variants use the same Rust interface and differ only in
// the bytes reserved and the offset at which payload writes begin.
struct Driver<const MODE: u8> {
    alloc: extern "C" fn(usize) -> *mut c_void,
    free: unsafe extern "C" fn(*mut c_void),
    resize: unsafe extern "C" fn(*mut c_void, usize) -> *mut c_void,
    size: unsafe extern "C" fn(*mut c_void) -> usize,
}

impl<const MODE: u8> Driver<MODE> {
    fn allocate(&self, n: usize) -> Block {
        let p = if MODE == ABI {
            (self.alloc)(n).cast::<u8>()
        } else {
            // SAFETY: a nonempty layout covers the offset and the payload.
            let raw = unsafe { Heap.alloc(layout::<MODE>(n)) };
            assert!(!raw.is_null());
            unsafe { raw.add(extra::<MODE>()) }
        };
        assert!(!p.is_null());
        // SAFETY: every generated size is positive. Write in reverse order
        // so even a one-byte object has the same marker after a resize.
        unsafe {
            p.add(n - 1).write_volatile(29);
            p.write_volatile(17);
        }
        Block { p, n }
    }

    fn free(&self, b: Block) -> u64 {
        // SAFETY: the slot transfers one live object of the original family.
        unsafe {
            let v = b.p.read_volatile();
            if MODE == ABI {
                (self.free)(b.p.cast());
            } else {
                Heap.dealloc(b.p.sub(extra::<MODE>()), layout::<MODE>(b.n));
            }
            v as u64
        }
    }

    fn resize(&self, b: Block, n: usize) -> Block {
        // SAFETY: old and new sizes are positive, and the prefix offset and
        // alignment stay constant. Only the returned pointer survives success.
        let p = unsafe {
            if MODE == ABI {
                (self.resize)(b.p.cast(), n).cast::<u8>()
            } else {
                let offset = extra::<MODE>();
                let raw = Heap.realloc(b.p.sub(offset), layout::<MODE>(b.n), n + offset);
                assert!(!raw.is_null());
                raw.add(offset)
            }
        };
        assert!(!p.is_null());
        assert_eq!(unsafe { p.read_volatile() }, 17);
        Block { p, n }
    }

    fn query(&self, b: Block) -> usize {
        if MODE == ABI {
            // SAFETY: the slot stays live until the query finishes.
            unsafe { (self.size)(b.p.cast()) }
        } else {
            black_box(b.n)
        }
    }
}

#[derive(Default)]
struct Stats {
    #[cfg(feature = "counts")]
    lengths: std::collections::BTreeMap<usize, [usize; 6]>,
}

impl Stats {
    // Allocations, resizes, queries, frees, moved allocations, copied bytes.
    #[inline]
    fn add(&mut self, n: usize, index: usize, amount: usize) {
        #[cfg(feature = "counts")]
        {
            self.lengths.entry(n).or_default()[index] += amount;
        }
        #[cfg(not(feature = "counts"))]
        let _ = (n, index, amount);
    }

    #[cfg(feature = "counts")]
    fn finish<const MODE: u8>(self, row: &mut Value) {
        let mut sizes = Vec::new();
        for (n, [allocs, resizes, queries, frees, moves, copied]) in self.lengths {
            // Classify a fresh allocation. A resized block can retain slack.
            let storage = if MODE == ABI && n > bomalloc_core::ffi::LIMIT {
                Layout::from_size_align(n + ALIGN, bomalloc_core::ffi::PAGE).unwrap()
            } else {
                layout::<MODE>(n)
            };
            let (stride, pages) = bomalloc_core::inspect::storage(storage);
            sizes.push(
                json!({"n":n, "stride":stride, "pages":pages, "allocs":allocs,
                "resizes":resizes, "queries":queries, "frees":frees, "moves":moves,
                "copied":copied, "payload_copied":copied - extra::<MODE>() * moves}),
            );
        }
        if MODE == ABI {
            row["buffered_limit"] = json!(bomalloc_core::ffi::LIMIT);
        }
        row["sizes"] = json!(sizes);
    }
}

fn trace(case: &str) -> (Vec<Op>, usize, u64) {
    if case == "sqlite" {
        return capture::record();
    }
    if case == "resize" {
        let mut steps = vec![Op::Put(0, 64)];
        for n in [97, 256, 1024, 4096, 16384, 128] {
            steps.push(Op::Resize(0, n));
        }
        steps.push(Op::Free(0));
        return (steps.repeat(65536), 1, 0);
    }
    let fixed;
    let sizes: &[u32] = match case {
        "mixed" | "query" => &MIXED,
        "boundary" => &[
            15, 16, 17, 31, 32, 33, 127, 128, 129, 255, 256, 257, 511, 512, 513, 1023, 1024, 1025,
            2047, 2048, 2049,
        ],
        "near4k" => &[4064, 4080, 4081, 4095, 4096, 4097, 4112, 4128],
        _ => {
            fixed = [case.parse::<u32>().unwrap()];
            assert!((1..=16384).contains(&fixed[0]));
            &fixed
        }
    };
    let mut seed = 1691_u32;
    let mut steps = Vec::with_capacity(263168);
    for _ in 0..262144 {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        let id = (seed % 1024) as u16;
        steps.push(if case == "query" {
            Op::Size(id)
        } else {
            Op::Put(id, sizes[(seed >> 16) as usize % sizes.len()])
        });
    }
    (steps, 1024, 0)
}

fn replay<const MODE: u8>(case: &str, scale: usize) -> Value {
    let (ops, slots, sql) = trace(case);
    let signature = ops.iter().fold(0_u64, |hash, op| {
        let (kind, i, n) = match *op {
            Op::Put(i, n) => (1_u64, i, n),
            Op::Free(i) => (2, i, 0),
            Op::Size(i) => (3, i, 0),
            Op::Resize(i, n) => (4, i, n),
        };
        hash.wrapping_mul(1099511628211) ^ (kind << 48 | (i as u64) << 32 | n as u64)
    });
    let driver = black_box(Driver::<MODE> {
        alloc: bo::bo_malloc,
        free: bo::bo_free,
        resize: bo::bo_realloc,
        size: bo::bo_malloc_usable_size,
    });
    let mut live = vec![EMPTY; slots];
    let mut stats = Stats::default();
    let mut checksum = 0_u64;
    let per_run = match case {
        "resize" => 65536,
        "query" | "sqlite" => ops.len(),
        _ => 262144,
    };
    if case == "query" {
        for (id, b) in live.iter_mut().enumerate() {
            *b = driver.allocate(MIXED[id % 8] as usize);
        }
    }
    let begin = Instant::now();
    for _ in 0..scale {
        for &op in black_box(&ops) {
            match op {
                Op::Put(i, n) => {
                    let n = n as usize;
                    let slot = &mut live[i as usize];
                    let new = driver.allocate(n);
                    stats.add(n, 0, 1);
                    if !slot.p.is_null() {
                        stats.add(slot.n, 3, 1);
                        checksum += driver.free(*slot);
                    }
                    *slot = new;
                }
                Op::Size(i) => {
                    let b = live[i as usize];
                    assert!(!b.p.is_null());
                    // Usable capacity may include class rounding or a retained
                    // run. The trace and checksum describe logical lengths.
                    let capacity = driver.query(b);
                    assert!(capacity >= b.n);
                    stats.add(b.n, 2, 1);
                    checksum += b.n as u64;
                }
                Op::Free(i) => {
                    let old = std::mem::replace(&mut live[i as usize], EMPTY);
                    assert!(!old.p.is_null());
                    stats.add(old.n, 3, 1);
                    checksum += driver.free(old);
                }
                Op::Resize(i, n) => {
                    let n = n as usize;
                    let b = &mut live[i as usize];
                    assert!(!b.p.is_null());
                    let old = b.p.addr();
                    let new = driver.resize(*b, n);
                    stats.add(n, 1, 1);
                    if old != new.p.addr() {
                        stats.add(n, 4, 1);
                        stats.add(n, 5, n.min(b.n) + extra::<MODE>());
                    }
                    *b = new;
                }
            }
        }
    }
    let trace_ns = begin.elapsed().as_nanos();
    for b in live.iter().filter(|b| !b.p.is_null()) {
        if case != "query" {
            stats.add(b.n, 3, 1);
            checksum += driver.free(*b);
        } else {
            driver.free(*b);
        }
    }
    let ns = if case == "query" {
        trace_ns
    } else {
        begin.elapsed().as_nanos()
    };
    assert!(checksum > 0);
    let mut row = crate::sample(per_run * scale, checksum, ns);
    row["trace"] = json!(format!("{signature:016x}"));
    row["sqlite_checksum"] = json!(sql);
    #[cfg(feature = "counts")]
    stats.finish::<MODE>(&mut row);
    row
}

pub fn run(mode: &str, case: &str, scale: usize) -> Value {
    match mode {
        "raw" => replay::<RAW>(case, scale),
        "prefix" => replay::<PAD>(case, scale),
        "abi" => replay::<ABI>(case, scale),
        _ => panic!("unknown layout"),
    }
}
