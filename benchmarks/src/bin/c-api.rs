//! Named malloc-family entry points. Only the SQLite connection and the
//! explicit C API traffic use the selected allocator, never the harness.
#[path = "../sqlite.rs"]
mod sqlite;
use libsqlite3_sys as sql;
use sqlite::{methods, sqlite};
use std::ffi::c_void;
use std::hint::black_box;
use std::ptr::null_mut;
use std::time::Instant;

fn traffic(api: sql::sqlite3_mem_methods, case: &str, scale: usize) -> (usize, u64) {
    let alloc = api.xMalloc.unwrap();
    let free = api.xFree.unwrap();
    let resize = api.xRealloc.unwrap();
    let capacity = api.xSize.unwrap();
    let mut checksum = 0;
    let mut slots = [null_mut::<c_void>(); 1024];
    let mut seed = 1691_u32;
    let count = match case {
        "c-hot" => 2_000_000 * scale,
        "c-mixed" => 262_144 * scale,
        "c-resize" => 65_536 * scale,
        _ => panic!("unknown C workload"),
    };
    // SAFETY: allocations use one matching family throughout the
    // process. Each entry in slots uniquely owns its non-null pointer.
    unsafe {
        for i in 0..count {
            let n = if case == "c-mixed" {
                seed ^= seed << 13;
                seed ^= seed >> 17;
                seed ^= seed << 5;
                [16, 25, 40, 65, 120, 512, 4096, 8192][(seed >> 16) as usize % 8]
            } else {
                64
            };
            let mut p = alloc(black_box(n));
            assert!(!p.is_null());
            p.cast::<u8>().write_volatile(17);
            p.cast::<u8>().add(n as usize - 1).write_volatile(29);
            if case == "c-mixed" {
                let slot = &mut slots[seed as usize % 1024];
                if !slot.is_null() {
                    checksum += slot.cast::<u8>().read_volatile() as u64;
                    free(*slot);
                }
                *slot = p;
            } else {
                if case == "c-resize" {
                    for next in [97, 256, 1024, 4096, 16384, 128] {
                        p = resize(p, next);
                        assert!(!p.is_null() && capacity(p) >= next);
                    }
                }
                checksum += p.cast::<u8>().read_volatile() as u64;
                free(p);
            }
            checksum += i as u64;
        }
        for p in slots {
            if !p.is_null() {
                checksum += p.cast::<u8>().read_volatile() as u64;
                free(p);
            }
        }
    }
    (count, checksum)
}

fn main() {
    let args: Vec<_> = std::env::args().collect();
    if args.len() == 2 && args[1] == "--sqlite-version" {
        println!("{}", sql::SQLITE_VERSION.to_str().unwrap());
        return;
    }
    assert_eq!(args.len(), 4);
    let scale = args[3].parse::<usize>().unwrap();
    assert!(scale > 0);
    let api = methods(&args[1]);
    let begin = Instant::now();
    let (operations, checksum) = if args[2] == "sqlite" {
        sqlite(api, scale)
    } else {
        traffic(api, &args[2], scale)
    };
    let elapsed_ns = begin.elapsed().as_nanos();
    println!(r#"{{"operations":{operations},"elapsed_ns":{elapsed_ns},"checksum":{checksum}}}"#);
}
