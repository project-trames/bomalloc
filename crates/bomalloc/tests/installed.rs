use bomalloc::BoGlobalAllocator;
use std::collections::BTreeMap;
use std::sync::Arc;
use std::thread;

#[global_allocator]
static GLOBAL: BoGlobalAllocator = BoGlobalAllocator;

#[test]
fn standard_collections_cross_thread_ownership() {
    let mut tasks = Vec::new();
    // A boxed byte can return a pointer carrying only one byte of
    // access even though an idle link is a full pointer wide.
    for i in 0..32u8 {
        let tiny = std::hint::black_box(Box::new(i));
        drop(tiny);
        let larger = std::hint::black_box(Box::new([i; 16]));
        assert_eq!(larger[15], i);
    }
    let workers = if cfg!(miri) { 2 } else { 8 };
    let shared = Arc::new(String::from("held across threads"));
    for worker in 1u8..=workers {
        let shared = Arc::clone(&shared);
        let mut owned = vec![worker; 127];
        tasks.push(thread::spawn(move || {
            GLOBAL.set_thread_locality(Some(worker.into()));
            let mut map = BTreeMap::new();
            for i in 0..32 {
                map.insert(i, (Box::new([worker; 129]), Arc::clone(&shared)));
            }
            let sizes: &[usize] = if cfg!(miri) {
                &[4097, 8192, 300, 150]
            } else {
                &[4097, 8192, 65536, 1_048_577, 3_000_000, 300, 150]
            };
            for &n in sizes {
                owned.resize(n, 42);
                owned.shrink_to_fit();
                assert!(owned[..127].iter().all(|&v| v == worker));
                assert_eq!(*owned.last().unwrap(), 42);
            }
            GLOBAL.flush();
            (owned, map)
        }));
    }
    for task in tasks {
        let (owned, map) = task.join().unwrap();
        assert_eq!(owned.len(), 150);
        for (bytes, text) in map.into_values() {
            assert_eq!(bytes[128], owned[0]);
            assert!(Arc::ptr_eq(&shared, &text));
        }
    }
    assert_eq!(Arc::strong_count(&shared), 1);
    GLOBAL.collect();
}
