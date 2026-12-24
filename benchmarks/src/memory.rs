use crate::ops::{Alloc, Block};
use std::ptr::null_mut;
use std::time::Duration;

#[cfg(target_os = "macos")]
fn snapshot() -> (usize, usize) {
    let mut info = std::mem::MaybeUninit::<libc::rusage_info_v0>::uninit();
    // SAFETY: RUSAGE_INFO_V0 selects the layout of the output buffer.
    unsafe {
        let status = libc::proc_pid_rusage(
            libc::getpid(),
            libc::RUSAGE_INFO_V0,
            info.as_mut_ptr().cast(),
        );
        assert_eq!(status, 0);
        let info = info.assume_init();
        (
            info.ri_resident_size as usize,
            info.ri_phys_footprint as usize,
        )
    }
}

#[cfg(target_os = "linux")]
fn snapshot() -> (usize, usize) {
    let text = std::fs::read_to_string("/proc/self/statm").unwrap();
    let pages: usize = text.split_whitespace().nth(1).unwrap().parse().unwrap();
    (
        pages * unsafe { libc::sysconf(libc::_SC_PAGESIZE) as usize },
        0,
    )
}

fn trim(name: &str) {
    match name {
        "bo" => {
            bomalloc::BoGlobalAllocator.collect();
        }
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
        _ => panic!("no purge API for {name}"),
    }
}

pub fn burst(a: impl Alloc, allocator: &str, pinned: bool) {
    let (before, fp_before) = snapshot();
    let mut live = Vec::with_capacity(16384);
    for _ in 0..16384 {
        let b = Block::new(a, 4096, 16);
        b.touch_pages();
        live.push(b);
    }
    let (full, fp_full) = snapshot();
    let mut survivors = Vec::new();
    for (i, block) in live.into_iter().enumerate() {
        if pinned && i % 64 == 0 {
            survivors.push(block);
        } else {
            block.free(a);
        }
    }
    let (freed, fp_freed) = snapshot();
    std::thread::sleep(Duration::from_millis(200));
    let (idle, fp_idle) = snapshot();
    trim(allocator);
    let (trimmed, fp_trimmed) = snapshot();
    for b in survivors {
        b.touch();
        b.free(a);
    }
    trim(allocator);
    let (final_rss, fp_final_rss) = snapshot();
    println!(
        r#"{{"before":{before},"full":{full},"freed":{freed},"idle":{idle},"trimmed":{trimmed},"final":{final_rss},"fp_before":{fp_before},"fp_full":{fp_full},"fp_freed":{fp_freed},"fp_idle":{fp_idle},"fp_trimmed":{fp_trimmed},"fp_final":{fp_final_rss}}}"#
    );
}
