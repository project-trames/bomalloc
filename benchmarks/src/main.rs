mod measure;
use measure::measure;
use std::ptr::null_mut;
mod memory;
mod ops;
mod traffic;
mod work;

fn trim(name: &str) {
    match name {
        "bo" => {
            bomalloc::BoGlobalAllocator.collect();
        }
        #[cfg(feature = "extended")]
        "sn" => unsafe { bomalloc_compare::peers::sn_collect() },
        #[cfg(feature = "extended")]
        "rp" => unsafe { bomalloc_compare::peers::rpmalloc_thread_collect() },
        "mi" => unsafe { mimalloc::sys::mi_collect(true) },
        "je" => unsafe {
            // MALLCTL_ARENAS_ALL is 4096 in the pinned jemalloc headers.
            for key in [c"thread.tcache.flush", c"arena.4096.purge"] {
                assert_eq!(
                    tikv_jemalloc_sys::mallctl(key.as_ptr(), null_mut(), null_mut(), null_mut(), 0),
                    0
                );
            }
        },
        #[cfg(target_os = "macos")]
        "sys" => unsafe {
            unsafe extern "C" {
                fn malloc_zone_pressure_relief(
                    zone: *mut libc::malloc_zone_t,
                    goal: usize,
                ) -> usize;
            }
            malloc_zone_pressure_relief(null_mut(), 0);
        },
        #[cfg(all(target_os = "linux", target_env = "gnu"))]
        "sys" => unsafe {
            libc::malloc_trim(0);
        },
        #[cfg(windows)]
        "sys" => unsafe {
            // Rust's System heap is the process heap. Compact it without
            // evicting the working set of unrelated process allocations.
            use windows_sys::Win32::System::Memory::{GetProcessHeap, HeapCompact};
            HeapCompact(GetProcessHeap(), 0);
        },
        _ => panic!("no purge API for {name}"),
    }
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    assert_eq!(args.len(), 5, "allocator workload threads scale");
    let allocator = args[1].as_str();
    let threads = args[3].parse().unwrap();
    let scale = args[4].parse().unwrap();
    let name = &args[2];
    match allocator {
        "bo" => measure(bomalloc::BoGlobalAllocator, allocator, name, threads, scale),
        "mi" => measure(mimalloc::MiMalloc, allocator, name, threads, scale),
        "je" => measure(tikv_jemallocator::Jemalloc, allocator, name, threads, scale),
        #[cfg(feature = "extended")]
        "sn" => measure(bomalloc_compare::peers::Sn, allocator, name, threads, scale),
        #[cfg(feature = "extended")]
        "rp" => measure(bomalloc_compare::peers::Rp, allocator, name, threads, scale),
        "sys" => measure(std::alloc::System, allocator, name, threads, scale),
        _ => panic!("unknown allocator: {allocator}"),
    }
}
