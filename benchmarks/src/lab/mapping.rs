//! Linux mapping-density experiment, using the system heap for metadata.
use bomalloc::BoGlobalAllocator as Heap;
use bomalloc_core::{SEGMENT_SIZE, SLICE_SIZE};
use serde_json::{Value, json};
use std::alloc::{GlobalAlloc, Layout};
use std::hint::black_box;
use std::ptr::NonNull;
use std::time::Instant;

fn point() -> Value {
    let text = std::fs::read_to_string("/proc/self/smaps_rollup").unwrap();
    let bytes = |field: &str| {
        let line = text.lines().find(|line| line.starts_with(field)).unwrap();
        line.split_whitespace()
            .nth(1)
            .unwrap()
            .parse::<usize>()
            .unwrap()
            * 1024
    };
    json!({"reserved":Heap.reserved(),"rss":bytes("Rss:"),"thp":bytes("AnonHugePages:")})
}

pub fn measure(mode: &str, case: &str, scale: usize) -> Value {
    let stride = case.parse::<usize>().unwrap();
    assert!(matches!(stride, 64 | 4096));
    let layout = Layout::from_size_align(stride, 16).unwrap();
    let per_slice = SLICE_SIZE / stride;
    let per_segment = (SEGMENT_SIZE / SLICE_SIZE - 1) * per_slice;
    let segments = scale * 8;
    let n = segments * per_segment;
    let write = |i: usize| match mode {
        "dense" => true,
        "none" => false,
        "sparse" => i.is_multiple_of(per_slice),
        "fade" => i < 5 * per_segment || i.is_multiple_of(per_slice),
        "late" => i >= 4 * per_segment,
        _ => panic!("unknown density"),
    };
    // Fault in metadata first. Time only allocation, storing the pointer,
    // and the requested writes. Bookkeeping never uses the allocator tested.
    let mut objects = vec![NonNull::<u8>::dangling(); n];
    black_box(&mut objects);
    let before = point();
    let start = Instant::now();
    for (i, dst) in objects.iter_mut().enumerate() {
        // SAFETY: nonzero valid layout. Every pointer is returned once below.
        let p = NonNull::new(unsafe { Heap.alloc(layout) }).unwrap();
        *dst = p;
        if write(i) {
            unsafe { p.as_ptr().write_volatile(17) };
        }
    }
    let alloc_ns = start.elapsed().as_nanos();
    let full = point();
    assert_eq!(Heap.reserved(), segments * SEGMENT_SIZE);
    let mut checked = 0;
    for (i, p) in objects.iter().enumerate() {
        if write(i) {
            // SAFETY: read only initialized bytes, before any frees.
            assert_eq!(unsafe { p.as_ptr().read_volatile() }, 17);
            checked += 1;
        }
    }
    let start = Instant::now();
    for &p in &objects {
        // SAFETY: distinct live objects, paired with the original layout.
        unsafe { Heap.dealloc(p.as_ptr(), layout) };
    }
    let free_ns = start.elapsed().as_nanos();
    let freed = point();
    Heap.collect();
    assert_eq!(Heap.reserved(), 0);
    let after = point();
    json!({"counts":false,"operations":n,"checksum":n + checked,"writes":checked,
           "elapsed_ns":alloc_ns,"free_ns":free_ns,"combined_ns":alloc_ns+free_ns,
           "points":{"before":before,"full":full,"freed":freed,"final":after}})
}
