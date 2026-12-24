//! Isolated 64-bit address-range measurements. The harness uses System.
#![deny(unsafe_op_in_unsafe_fn)]

#[cfg(target_os = "linux")]
#[path = "../address/policy.rs"]
mod policy;
#[path = "../resident.rs"]
mod resident;
#[path = "../address/space.rs"]
mod space;
#[path = "../address/spread.rs"]
mod spread;

use bomalloc::BoGlobalAllocator as Heap;
use serde_json::{Value, json};
use std::alloc::{GlobalAlloc, Layout};
use std::ptr::NonNull;
use std::time::Instant;

const MIB: usize = 1 << 20;
const SAMPLES: usize = 128;
const READS: usize = SAMPLES * 1024;

fn point() -> Value {
    let (rss, footprint) = resident::snapshot();
    json!({"rss":rss,"footprint":footprint})
}

// Fixed number of probes independent of request size. The first and
// last bytes exercise offsets on both sides of the 32-bit boundary.
fn wide(a: &impl GlobalAlloc, bytes: usize) -> Value {
    let layout = Layout::from_size_align(bytes, 16).unwrap();
    let offsets: [usize; SAMPLES] = std::array::from_fn(|i| (bytes - 1) * i / (SAMPLES - 1));
    let before = point();
    let start = Instant::now();
    // SAFETY: layout is valid and nonzero. Null is an explicit outcome.
    let ptr = unsafe { a.alloc(layout) };
    let alloc_ns = start.elapsed().as_nanos();
    let Some(base) = NonNull::new(ptr) else {
        return json!({"status":"declined","bytes":bytes,"alloc_ns":alloc_ns});
    };
    assert_eq!(base.as_ptr().addr() % layout.align(), 0);
    let allocated = point();
    let start = Instant::now();
    for (i, offset) in offsets.into_iter().enumerate() {
        // SAFETY: the last offset is exactly bytes - 1, within the object.
        unsafe { base.as_ptr().add(offset).write_volatile((i + 1) as u8) };
    }
    let touch_ns = start.elapsed().as_nanos();
    let full = point();
    let start = Instant::now();
    let mut checksum = 0u64;
    for i in 0..READS {
        let index = i.wrapping_mul(73) % SAMPLES;
        // SAFETY: this permutation visits only the initialized offsets.
        checksum += unsafe { base.as_ptr().add(offsets[index]).read_volatile() } as u64;
    }
    let read_ns = start.elapsed().as_nanos();
    assert_eq!(checksum, (READS * (SAMPLES + 1) / 2) as u64);
    for (i, offset) in offsets.into_iter().enumerate() {
        assert_eq!(
            unsafe { base.as_ptr().add(offset).read_volatile() },
            (i + 1) as u8
        );
    }
    let start = Instant::now();
    // SAFETY: paired allocator and original layout, no further accesses.
    unsafe { a.dealloc(base.as_ptr(), layout) };
    let free_ns = start.elapsed().as_nanos();
    let freed = point();
    json!({"status":"ok","bytes":bytes,"writes":SAMPLES,"reads":READS,"checksum":checksum,
           "alloc_ns":alloc_ns,"touch_ns":touch_ns,"read_ns":read_ns,"free_ns":free_ns,
           "cycle_ns":alloc_ns+touch_ns+free_ns,
           "points":{"before":before,"allocated":allocated,"full":full,"freed":freed}})
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(
        args.len(),
        4,
        "address-span wide ALLOCATOR MiB | spread STRIDE MiB"
    );
    let mib: usize = args[3].parse().unwrap();
    let result = match args[1].as_str() {
        #[cfg(target_os = "linux")]
        "policy" => policy::measure(&args[2], mib),
        "wide" => {
            assert!((64..=65536).contains(&mib));
            // Windows may charge commit for the full request.
            #[cfg(windows)]
            assert!(mib <= 256);
            let bytes = mib * MIB;
            match args[2].as_str() {
                "bo" => wide(&Heap, bytes),
                "mi" => wide(&mimalloc::MiMalloc, bytes),
                "je" => wide(&tikv_jemallocator::Jemalloc, bytes),
                "sys" => wide(&std::alloc::System, bytes),
                _ => panic!("unknown allocator"),
            }
        }
        "spread" => {
            assert!((128..=1048576).contains(&mib));
            spread::measure(args[2].parse().unwrap(), mib * MIB)
        }
        _ => panic!("unknown group"),
    };
    println!("{result}");
}
