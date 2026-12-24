//! Diagnostic for search cost as previously populated segments accumulate.
//! Timings cover allocation only. All objects stay live until the batch ends.
#[path = "../examples/support/mod.rs"]
mod support;
use bomalloc_core::{Arena, SEGMENT_SIZE, SLICE_SIZE};
use std::alloc::Layout;
use std::hint::black_box;
use std::time::Instant;
use support::Host;

fn fill(size: usize, per_segment: usize, segments: usize) -> f64 {
    let arena = Arena::new(Host, segments * SEGMENT_SIZE);
    let mut local = arena.local();
    let layout = Layout::from_size_align(size, 16).unwrap();
    let count = per_segment * segments;
    let mut live = Vec::with_capacity(count);
    let start = Instant::now();
    for _ in 0..count {
        live.push(black_box(local.try_alloc(layout).unwrap()));
    }
    let nanos = start.elapsed().as_nanos();
    assert_eq!(arena.reserved(), segments * SEGMENT_SIZE);
    local.flush();
    for p in live {
        // SAFETY: exact allocations from this arena, each returned once.
        unsafe { arena.deallocate(p, layout) };
    }
    assert_eq!(arena.collect(), segments * SEGMENT_SIZE);
    nanos as f64 / count as f64
}

fn main() {
    println!("bytes,segments,median_ns_per_alloc");
    let payload = SEGMENT_SIZE - SLICE_SIZE;
    for (size, per_segment) in [
        (64, payload / 64),
        (4096, payload / 4096),
        (4097, payload / 8192),
        (131072, payload / 131072),
    ] {
        for segments in [1, 8, 32] {
            let mut runs = [0.0; 5];
            for run in &mut runs {
                *run = fill(size, per_segment, segments);
            }
            runs.sort_by(f64::total_cmp);
            println!("{size},{segments},{:.1}", runs[runs.len() / 2]);
        }
    }
}
