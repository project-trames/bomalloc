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

const LARGE: [usize; 10] = [2, 7, 4, 5, 11, 3, 10, 8, 12, 2];

type Observation = (usize, usize);

fn report(requested: usize, kept: usize, points: [Observation; 6]) {
    let [
        (before, fp_before),
        (full, fp_full),
        (freed, fp_freed),
        (idle, fp_idle),
        (trimmed, fp_trimmed),
        (final_rss, fp_final_rss),
    ] = points;
    println!(
        r#"{{"requested":{requested},"kept":{kept},"before":{before},"full":{full},"freed":{freed},"idle":{idle},"trimmed":{trimmed},"final":{final_rss},"fp_before":{fp_before},"fp_full":{fp_full},"fp_freed":{fp_freed},"fp_idle":{fp_idle},"fp_trimmed":{fp_trimmed},"fp_final":{fp_final_rss}}}"#
    );
}

pub fn measure(a: impl Alloc, allocator: &str, case: &str, threads: usize) {
    if matches!(case, "idle-workers" | "idle-mixed" | "large-wave") {
        let sizes = match case {
            "large-wave" => LARGE.map(|n| n << 20).to_vec(),
            "idle-mixed" => {
                let mut seed = 7919_u32;
                (0..1024)
                    .map(|_| {
                        seed ^= seed << 13;
                        seed ^= seed >> 17;
                        seed ^= seed << 5;
                        1 + seed as usize % 4096
                    })
                    .collect()
            }
            _ => vec![64; 512],
        };
        return idle_workers(a, allocator, threads, &sizes);
    }
    let count = match case {
        "large-live" => LARGE.len(),
        "fragmented" => 65_536,
        _ => 16_384,
    };
    let mut state = 7919_u32;
    let mut sizes = LARGE.into_iter();
    let mut requested = 0;
    let mut kept = 0;
    let mut live = Vec::with_capacity(count);
    let mut survivors = Vec::new();
    let before = snapshot();
    for i in 0..count {
        let size = match case {
            "fragmented" => {
                state ^= state << 13;
                state ^= state >> 17;
                state ^= state << 5;
                1 + (state as usize % 2048)
            }
            "large-live" => sizes.next().unwrap() << 20,
            _ => 4096,
        };
        let b = Block::new(a, size, 16);
        b.touch_pages();
        b.touch();
        requested += size;
        if (case == "pinned" && i.is_multiple_of(64))
            || (case == "fragmented" && i.is_multiple_of(32))
        {
            survivors.push(b);
            kept += size;
        } else {
            live.push(b);
        }
    }
    let full = snapshot();
    for block in live {
        block.free(a);
    }
    let freed = snapshot();
    std::thread::sleep(Duration::from_millis(200));
    let idle = snapshot();
    trim(allocator);
    let trimmed = snapshot();
    for b in survivors {
        b.verify();
        b.free(a);
    }
    trim(allocator);
    report(
        requested,
        kept,
        [before, full, freed, idle, trimmed, snapshot()],
    );
}

// Keep all workers alive until the explicit trim step. Each participant
// trims its own allocator to allow per-thread caches to cooperate.
fn idle_workers(a: impl Alloc, allocator: &str, threads: usize, sizes: &[usize]) {
    let gate = std::sync::Barrier::new(threads + 1);
    let (before, full, freed, idle, trimmed) = std::thread::scope(|scope| {
        for _ in 0..threads {
            scope.spawn(|| {
                let mut live = Vec::with_capacity(sizes.len());
                gate.wait();
                gate.wait();
                for &size in sizes {
                    let b = Block::new(a, size, 16);
                    b.touch_pages();
                    b.touch();
                    live.push(b);
                }
                gate.wait();
                gate.wait();
                for b in live {
                    b.free(a);
                }
                gate.wait();
                gate.wait();
                trim(allocator);
                gate.wait();
                gate.wait();
            });
        }
        gate.wait();
        let before = snapshot();
        gate.wait();
        gate.wait();
        let full = snapshot();
        gate.wait();
        gate.wait();
        let freed = snapshot();
        std::thread::sleep(Duration::from_millis(200));
        let idle = snapshot();
        gate.wait();
        gate.wait();
        trim(allocator);
        let trimmed = snapshot();
        gate.wait();
        (before, full, freed, idle, trimmed)
    });
    trim(allocator);
    report(
        threads * sizes.iter().sum::<usize>(),
        0,
        [before, full, freed, idle, trimmed, snapshot()],
    );
}
