use bomalloc::BoGlobalAllocator;
use std::thread;

#[global_allocator]
static GLOBAL: BoGlobalAllocator = BoGlobalAllocator;

#[test]
fn standard_collections_cross_thread_ownership() {
    let mut tasks = Vec::new();
    for worker in 1u8..=8 {
        let mut owned = vec![worker; 127];
        tasks.push(thread::spawn(move || {
            for n in [4097, 8192, 65536, 1_048_577, 3_000_000, 300, 150] {
                owned.resize(n, 42);
                owned.shrink_to_fit();
                assert!(owned[..127].iter().all(|&v| v == worker));
                assert_eq!(*owned.last().unwrap(), 42);
            }
            GLOBAL.flush();
            owned
        }));
    }
    for task in tasks {
        assert_eq!(task.join().unwrap().len(), 150);
    }
    GLOBAL.collect();
}
