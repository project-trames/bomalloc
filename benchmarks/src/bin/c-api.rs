//! Named malloc-family entry points. Only the SQLite connection and the
//! explicit C API traffic use the selected allocator, never the harness.
use bomalloc_ffi as bo;
use libsqlite3_sys as sql;
use mimalloc::sys as mi;
use std::ffi::{CStr, c_int, c_void};
use std::hint::black_box;
use std::ptr::null_mut;
use std::time::Instant;
use tikv_jemalloc_sys as je;

#[cfg(target_os = "macos")]
use libc::malloc_size as system_size;
#[cfg(target_os = "linux")]
use libc::malloc_usable_size as system_size;

unsafe extern "C" fn round(n: c_int) -> c_int {
    if n <= 0 {
        return 0;
    }
    n.checked_add(15).map_or(0, |v| v & !15)
}
unsafe extern "C" fn init(_: *mut c_void) -> c_int {
    sql::SQLITE_OK
}
unsafe extern "C" fn shutdown(_: *mut c_void) {}

// Each implementation uses the same adapters, SQLite memory statistics,
// and 16-byte rounding. xSize queries the actual C allocation.
macro_rules! methods {
    ($allocate:path,$release:path,$resize:path,$capacity:path) => {{
        unsafe extern "C" fn alloc(n: c_int) -> *mut c_void {
            let f: unsafe extern "C" fn(usize) -> *mut c_void = $allocate;
            if n <= 0 {
                null_mut()
            } else {
                unsafe { f(n as usize) }
            }
        }
        unsafe extern "C" fn realloc(p: *mut c_void, n: c_int) -> *mut c_void {
            if n <= 0 {
                null_mut()
            } else {
                unsafe { $resize(p, n as usize) }
            }
        }
        unsafe extern "C" fn size(p: *mut c_void) -> c_int {
            let n = unsafe { $capacity(p) };
            n.min(c_int::MAX as usize) as c_int
        }
        sql::sqlite3_mem_methods {
            xMalloc: Some(alloc),
            xFree: Some($release),
            xRealloc: Some(realloc),
            xSize: Some(size),
            xRoundup: Some(round),
            xInit: Some(init),
            xShutdown: Some(shutdown),
            pAppData: null_mut(),
        }
    }};
}

fn methods(name: &str) -> sql::sqlite3_mem_methods {
    match name {
        "bo" => methods!(
            bo::bo_malloc,
            bo::bo_free,
            bo::bo_realloc,
            bo::bo_malloc_usable_size
        ),
        "mi" => methods!(
            mi::mi_malloc,
            mi::mi_free,
            mi::mi_realloc,
            mi::mi_usable_size
        ),
        "je" => methods!(je::malloc, je::free, je::realloc, je::malloc_usable_size),
        "sys" => methods!(libc::malloc, libc::free, libc::realloc, system_size),
        _ => panic!("unknown allocator"),
    }
}

fn ok(code: c_int) {
    assert_eq!(code, sql::SQLITE_OK);
}

fn sqlite(mut api: sql::sqlite3_mem_methods, scale: usize) -> (usize, u64) {
    let mut checksum = 0;
    // SAFETY: this process has no other SQLite users. Configure before
    // initialization, use a private database and finalize all statements
    // before shutdown. The function pointers have static lifetime.
    unsafe {
        assert_eq!(
            CStr::from_ptr(sql::sqlite3_libversion()),
            sql::SQLITE_VERSION
        );
        ok(sql::sqlite3_config(sql::SQLITE_CONFIG_MALLOC, &raw mut api));
        ok(sql::sqlite3_initialize());
        for _ in 0..scale {
            let mut db = null_mut();
            ok(sql::sqlite3_open(c":memory:".as_ptr(), &mut db));
            let workload=c"
                PRAGMA temp_store=MEMORY;
                BEGIN;
                CREATE TABLE items(id INTEGER PRIMARY KEY, bucket INT, path TEXT, payload BLOB);
                WITH RECURSIVE n(x) AS (VALUES(1) UNION ALL SELECT x+1 FROM n WHERE x<12000)
                INSERT INTO items SELECT x,x%73,printf('pkg/%d/file-%d.rs',x%17,x),zeroblob(x%593) FROM n;
                CREATE INDEX by_path ON items(path);
                UPDATE items SET path=path||'.new' WHERE bucket%3=0;
                DELETE FROM items WHERE id%11=0;
                COMMIT;";
            ok(sql::sqlite3_exec(
                db,
                workload.as_ptr(),
                None,
                null_mut(),
                null_mut(),
            ));
            let query = c"SELECT bucket,count(*),sum(length(payload)+length(path)) FROM items
                         GROUP BY bucket ORDER BY 3 DESC,1";
            let mut statement = null_mut();
            ok(sql::sqlite3_prepare_v2(
                db,
                query.as_ptr(),
                -1,
                &mut statement,
                null_mut(),
            ));
            let mut rows = 0;
            loop {
                match sql::sqlite3_step(statement) {
                    sql::SQLITE_ROW => {
                        rows += sql::sqlite3_column_int64(statement, 1);
                        checksum += (1 + sql::sqlite3_column_int64(statement, 0)) as u64
                            * sql::sqlite3_column_int64(statement, 2) as u64;
                    }
                    sql::SQLITE_DONE => break,
                    error => panic!("SQLite step failed with {error}"),
                }
            }
            assert_eq!(rows, 12000 - 12000 / 11);
            ok(sql::sqlite3_finalize(statement));
            ok(sql::sqlite3_close(db));
        }
        assert!(sql::sqlite3_memory_highwater(0) > 0);
        ok(sql::sqlite3_shutdown());
        assert_eq!(sql::sqlite3_memory_used(), 0);
    }
    (12000 * scale, checksum)
}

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
