//! Untimed per-worker replay. No other thread uses the diagnostic counters.
#[allow(dead_code)]
#[path = "../ops.rs"]
mod ops;
#[path = "../resident.rs"]
mod resident;
#[allow(dead_code)]
#[path = "../work.rs"]
mod work;

use bomalloc::{Arena, OsSource};
use bomalloc_core::inspect;
use serde_json::json;
use std::alloc::Layout;

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 4, "refill fixed|reserve WORKER SCALE");
    let worker: usize = args[2].parse().unwrap();
    let scale: usize = args[3].parse().unwrap();
    assert!(worker < 8 && (1..=16).contains(&scale));
    let arena = Arena::new(OsSource, usize::MAX);
    let local = arena.local_buffered().with_automatic_collection();
    let mut local = match args[1].as_str() {
        "fixed" => local,
        "reserve" => local.with_page_reserve(),
        _ => panic!("unknown policy"),
    };
    let mut slots = [None; 1024];
    let mut state = (123456 + worker * 2) | 1;
    let mut requests = [0usize; 4];
    let mut refills = [0usize; 4];
    let mut small_searches = 0;
    let mut checksum = 0u64;
    let operations = 131_072 * scale;
    let before = resident::snapshot();
    for _ in 0..operations {
        let (index, size) = work::mixed_request(&mut state, "mixed");
        if let Some((p, l)) = slots[index].take() {
            // SAFETY: this slot transfers its unique live allocation.
            unsafe { local.deallocate(p, l) };
        }
        let layout = Layout::from_size_align(size, 16).unwrap();
        let p = local.try_alloc(layout).unwrap();
        // A page run that misses its bin needs a directory search. Count
        // requests needing a search, not the number of segments scanned.
        let searched = usize::from(inspect::reset_search()[0] != 0);
        if size >= 8192 {
            let i = size.ilog2() as usize - 13;
            assert_eq!(8192 << i, size);
            requests[i] += 1;
            refills[i] += searched;
        } else {
            small_searches += searched;
        }
        // SAFETY: the new block spans both endpoints.
        unsafe {
            p.as_ptr().write_volatile(17);
            p.as_ptr().add(size - 1).write_volatile(17);
        }
        slots[index] = Some((p, layout));
        checksum = checksum
            .wrapping_mul(31)
            .wrapping_add((size + index) as u64);
    }
    let page_returns = inspect::reset_page_returns();
    let sweeps = inspect::reset()[7];
    let (capacity, cached) = local.inspect_bins(|_| {});
    for (p, l) in slots.into_iter().flatten() {
        // SAFETY: each survivor is returned exactly once.
        unsafe { local.deallocate(p, l) };
    }
    let (idle_capacity, idle_cached) = local.inspect_bins(|_| {});
    let reserved = arena.reserved();
    let idle = resident::snapshot();
    local.flush();
    arena.collect();
    assert_eq!(arena.reserved(), 0);
    let trimmed = resident::snapshot();
    println!(
        "{}",
        json!({ "operations":operations, "checksum":checksum, "requests":requests,
        "refills":refills, "small_searches":small_searches, "page_returns":page_returns,
        "before":before, "idle":idle, "trimmed":trimmed,
        "sweeps":sweeps, "capacity":capacity, "cached":cached,
        "idle_capacity":idle_capacity, "idle_cached":idle_cached, "reserved":reserved })
    );
}
