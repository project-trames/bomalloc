//! Diagnostic for search cost as previously populated segments accumulate.
//! Timings cover allocation only. All objects stay live until the batch ends.
#[path = "../examples/support/mod.rs"]
mod support;
use bomalloc_core::{Arena, SEGMENT_SIZE, SLICE_SIZE};
use std::alloc::Layout;
use std::hint::black_box;
#[cfg(not(feature = "bench-counters"))]
use std::time::Instant;
use support::Host;

#[cfg(not(feature = "bench-counters"))]
type Sample = f64;
#[cfg(feature = "bench-counters")]
type Sample = [usize; 3];

fn fill(size: usize, per_segment: usize, segments: usize) -> Sample {
    let arena = Arena::new(Host, segments * SEGMENT_SIZE);
    let mut local = arena.local();
    let layout = Layout::from_size_align(size, 16).unwrap();
    let count = per_segment * segments;
    let mut live = Vec::with_capacity(count);
    #[cfg(feature = "bench-counters")]
    bomalloc_core::inspect::reset_search();
    #[cfg(not(feature = "bench-counters"))]
    let start = Instant::now();
    for _ in 0..count {
        live.push(black_box(local.try_alloc(layout).unwrap()));
    }
    #[cfg(not(feature = "bench-counters"))]
    let sample = start.elapsed().as_nanos() as f64 / count as f64;
    #[cfg(feature = "bench-counters")]
    let sample = bomalloc_core::inspect::reset_search();
    assert_eq!(arena.reserved(), segments * SEGMENT_SIZE);
    local.flush();
    for p in live {
        // SAFETY: exact allocations from this arena, each returned once.
        unsafe { arena.deallocate(p, layout) };
    }
    assert_eq!(arena.collect(), segments * SEGMENT_SIZE);
    sample
}

fn main() {
    #[cfg(not(feature = "bench-counters"))]
    println!("bytes,segments,median_ns_per_alloc");
    #[cfg(feature = "bench-counters")]
    println!("bytes,segments,allocations,lookups,headers,visits");
    let payload = SEGMENT_SIZE - SLICE_SIZE;
    for (size, per_segment) in [
        (64, payload / 64),
        (4096, payload / 4096),
        (4097, payload / SLICE_SIZE * (SLICE_SIZE / 4608)),
        (4609, payload / 8192),
        (131072, payload / 131072),
        (1048576, 1),
    ] {
        for segments in [1, 8, 32, 128, 512] {
            if segments > 32 && size < 131072 {
                continue;
            }
            #[cfg(feature = "bench-counters")]
            {
                let [lookups, headers, visits] = fill(size, per_segment, segments);
                let allocations = per_segment * segments;
                assert!(lookups > 0 && visits <= headers);
                if size >= 131072 {
                    // Each subsequent allocation examines only the latest
                    // segment, including when a shard gains a new head.
                    assert_eq!(headers, allocations - 1);
                }
                println!("{size},{segments},{allocations},{lookups},{headers},{visits}");
            }
            #[cfg(not(feature = "bench-counters"))]
            {
                let mut runs = [0.0; 5];
                for run in &mut runs {
                    *run = fill(size, per_segment, segments);
                }
                runs.sort_by(f64::total_cmp);
                println!("{size},{segments},{:.1}", runs[runs.len() / 2]);
            }
        }
    }
}
