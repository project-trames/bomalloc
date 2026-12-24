use crate::point;
use crate::space::{SEGMENTS, Space};
use bomalloc_core::{Arena, SEGMENT_SIZE, SLICE_SIZE};
use serde_json::{Value, json};
use std::alloc::Layout;
use std::hint::black_box;
use std::ptr::NonNull;
use std::sync::Barrier;
use std::thread;
use std::time::Instant;

const WORKERS: usize = 4;

struct Object(NonNull<u8>);
// SAFETY: the workers are given disjoint partitions and return each
// object exactly once to the same shared arena.
unsafe impl Send for Object {}

fn issue<const WRITE: bool>(
    objects: &mut [Object],
    local: &mut bomalloc_core::Local<&Space>,
    l: Layout,
) -> u128 {
    let start = Instant::now();
    for obj in objects {
        let p = local.try_alloc(l).expect("fixed arena exhausted");
        obj.0 = p;
        if WRITE {
            // SAFETY: this allocation is live and exclusively owned.
            unsafe { p.as_ptr().write_volatile(17) };
        }
    }
    start.elapsed().as_nanos()
}

// Sort only numeric addresses, never reconstruct a pointer. Every expected
// range has disjoint objects and exactly the intended population.
fn validate(space: &Space, objects: &[Object], bytes: usize) -> Vec<usize> {
    let mut addresses: Vec<_> = objects.iter().map(|p| p.0.as_ptr().addr()).collect();
    addresses.sort_unstable();
    let per = addresses.len() / SEGMENTS;
    for (i, range) in addresses.chunks_exact(per).enumerate() {
        let base = space.address(i);
        assert!(range[0] >= base + SLICE_SIZE);
        assert!(range[per - 1] + bytes <= base + SEGMENT_SIZE);
        assert!(range.windows(2).all(|p| p[1] - p[0] >= bytes));
    }
    addresses
}

fn transfer(arena: &Arena<&Space>, objects: &mut [Object], l: Layout) -> u128 {
    let ready = &Barrier::new(WORKERS + 1);
    let chunk = objects.len() / WORKERS;
    thread::scope(|scope| {
        for partition in objects.chunks_exact_mut(chunk) {
            scope.spawn(move || {
                let mut remote = arena.local_batched();
                ready.wait();
                ready.wait();
                for obj in partition {
                    // SAFETY: ownership transfers once. Reissue overwrites
                    // all pointer slots before they are read again.
                    unsafe { remote.deallocate(obj.0, l) };
                }
                remote.flush();
                ready.wait();
            });
        }
        ready.wait();
        let start = Instant::now();
        ready.wait();
        ready.wait();
        start.elapsed().as_nanos()
    })
}

pub fn measure(bytes: usize, span: usize) -> Value {
    assert!(matches!(bytes, 64 | 4096 | 131072 | 1048576));
    let layout = Layout::from_size_align(bytes, 16).unwrap();
    let per = (SEGMENT_SIZE - SLICE_SIZE) / bytes;
    let n = per * SEGMENTS;
    let mut objects: Vec<_> = (0..n).map(|_| Object(NonNull::dangling())).collect();
    black_box(&mut objects);
    let before = point();
    let start = Instant::now();
    let space = match Space::new(span) {
        Ok(space) => space,
        Err(error) => return json!({"status":"unavailable","span":span,"error":error.to_string()}),
    };
    let map_ns = start.elapsed().as_nanos();
    let covered = space.address(SEGMENTS - 1) + SEGMENT_SIZE - space.address(0);
    assert_eq!(covered, span);
    let reserved = SEGMENTS * SEGMENT_SIZE;
    let arena = Arena::new(&space, reserved);
    let prepared = point();
    let mut local = arena.local();
    let fill_ns = issue::<true>(&mut objects, &mut local, layout);
    let first = validate(&space, &objects, bytes);
    assert_eq!(arena.reserved(), reserved);
    let address_span = first[n - 1] + bytes - first[0];

    // Round-robin across distant segments. Initial fill is segment-major.
    // Check the assumed order outside the clock, including for page runs.
    for (i, group) in objects.chunks_exact(per).enumerate() {
        assert!(
            group
                .iter()
                .all(|obj| obj.0.as_ptr().addr() & !(SEGMENT_SIZE - 1) == space.address(i))
        );
    }
    let passes = 262144usize.div_ceil(n);
    let start = Instant::now();
    let mut checksum = 0u64;
    for _ in 0..passes {
        for offset in 0..per {
            for i in 0..SEGMENTS {
                let p = objects[i * per + offset].0;
                // SAFETY: every live object has the same initialized byte.
                checksum += unsafe { p.as_ptr().read_volatile() } as u64;
            }
        }
    }
    let read_ns = start.elapsed().as_nanos();
    assert_eq!(checksum, (passes * n * 17) as u64);
    let full = point();
    let free_ns = transfer(&arena, &mut objects, layout);
    let refill_ns = issue::<true>(&mut objects, &mut local, layout);
    assert_eq!(first, validate(&space, &objects, bytes));

    // A second transfer separates allocator work from payload writes.
    // Its timings are independently observed, never subtracted from the
    // combined pass. The returned address order can differ on reissue.
    let split_free_ns = transfer(&arena, &mut objects, layout);
    let alloc_only_ns = issue::<false>(&mut objects, &mut local, layout);
    let start = Instant::now();
    for object in &objects {
        // SAFETY: the complete third fill is live and exclusively owned.
        unsafe { object.0.as_ptr().write_volatile(29) };
    }
    let write_only_ns = start.elapsed().as_nanos();
    assert_eq!(first, validate(&space, &objects, bytes));
    for object in &objects {
        // SAFETY: third fill produced the same disjoint address set.
        assert_eq!(unsafe { object.0.as_ptr().read_volatile() }, 29);
        unsafe { local.deallocate(object.0, layout) };
    }
    drop(local);
    let start = Instant::now();
    assert_eq!(arena.collect(), reserved);
    let collect_ns = start.elapsed().as_nanos();
    drop(arena);
    space.verify();
    let start = Instant::now();
    drop(space);
    let unmap_ns = start.elapsed().as_nanos();
    let released = point();
    json!({"status":"ok","span":covered,"object_span":address_span,"bytes":bytes,
           "segments":SEGMENTS,"active_bytes":reserved,"objects":n,"workers":WORKERS,
           "reads":passes*n,"checksum":checksum,"map_ns":map_ns,"fill_ns":fill_ns,
           "read_ns":read_ns,"free_ns":free_ns,"refill_ns":refill_ns,
           "split_free_ns":split_free_ns,"alloc_only_ns":alloc_only_ns,"write_only_ns":write_only_ns,
           "cycle_ns":free_ns+refill_ns,"collect_ns":collect_ns,"unmap_ns":unmap_ns,
           "points":{"before":before,"prepared":prepared,"full":full,"released":released}})
}
