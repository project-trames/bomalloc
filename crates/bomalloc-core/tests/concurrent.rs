mod support;

use bomalloc_core::{Arena, SEGMENT_SIZE};
use std::alloc::Layout;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Barrier, mpsc};
use std::thread;
use support::{Backing, Owned};

#[test]
fn consumers_race_refill_and_reclamation() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE * 12);
    let done = AtomicBool::new(false);
    let workers = if cfg!(miri) { 2 } else { 4 };
    let count = if cfg!(miri) { 16 } else { 32_768 };
    thread::scope(|scope| {
        let arena = &arena;
        let done = &done;
        let collector = scope.spawn(move || {
            while !done.load(Ordering::Relaxed) {
                arena.collect();
                thread::yield_now();
            }
        });
        struct Finish<'a>(&'a AtomicBool);
        impl Drop for Finish<'_> {
            fn drop(&mut self) {
                self.0.store(true, Ordering::Relaxed);
            }
        }
        let finish = Finish(done);
        let mut senders = Vec::new();
        let mut threads = Vec::new();
        for worker in 0..workers {
            let (tx, rx) = mpsc::sync_channel::<(Owned, u8)>(32);
            senders.push(tx);
            threads.push(scope.spawn(move || {
                let mut local = if worker % 2 == 0 {
                    arena.local_batched()
                } else {
                    arena.local()
                };
                for (object, pattern) in rx {
                    let (p, l) = object.into_parts();
                    unsafe {
                        assert_eq!(p.as_ptr().read(), pattern);
                        assert_eq!(p.as_ptr().add(l.size() - 1).read(), pattern);
                        local.deallocate(p, l);
                    }
                }
            }));
        }
        let mut local = arena.local();
        let sizes = [
            32, 32, 32, 32, 4096, 4097, 8192, 64, 33, 64, 48, 32, 32, 32, 32, 32,
        ];
        for i in 0..count {
            let size = sizes[i % sizes.len()];
            let l = Layout::from_size_align(size, 8).unwrap();
            let p = local.try_alloc(l).expect("unexpected backing exhaustion");
            let pattern = i as u8;
            unsafe {
                p.as_ptr().write(pattern);
                p.as_ptr().add(l.size() - 1).write(pattern);
            }
            senders[i % workers]
                .send((Owned::new(p, l), pattern))
                .unwrap();
            if i % 257 == 0 {
                local.flush();
            }
        }
        drop(local);
        drop(senders);
        for t in threads {
            t.join().unwrap();
        }
        drop(finish);
        collector.join().unwrap();
    });
    arena.collect();
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn last_return_can_race_lease_drop_and_collect() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE);
    for size in [16, 4096, 4097, 512 * 1024 + 1] {
        let l = Layout::from_size_align(size, 16).unwrap();
        let mut local = arena.local();
        let p = local.try_alloc(l).unwrap();
        let block = Owned::new(p, l);
        thread::scope(|scope| {
            let arena = &arena;
            scope.spawn(move || {
                let (p, l) = block.into_parts();
                unsafe { arena.deallocate(p, l) };
            });
            scope.spawn(|| arena.collect());
            local.flush();
        });
        arena.collect();
        assert_eq!(arena.reserved(), 0);
    }
}

#[test]
fn concurrent_growth_cannot_overcharge_the_arena() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, SEGMENT_SIZE * 2);
    let workers = 6;
    let barrier = Barrier::new(workers);
    thread::scope(|scope| {
        let mut handles = Vec::new();
        for _ in 0..workers {
            handles.push(scope.spawn(|| {
                let l = Layout::from_size_align(SEGMENT_SIZE, 4096).unwrap();
                barrier.wait();
                let ptr = arena.try_alloc(l);
                barrier.wait();
                let total = arena.reserved();
                barrier.wait();
                if let Some(p) = ptr {
                    unsafe { arena.deallocate(p, l) };
                }
                (ptr.is_some() as usize, total)
            }));
        }
        let mut succeeded = 0;
        for h in handles {
            let (count, total) = h.join().unwrap();
            assert_eq!(total, 2 * SEGMENT_SIZE);
            succeeded += count;
        }
        assert_eq!(succeeded, 2);
    });
    assert_eq!(arena.reserved(), 0);
}

#[test]
fn multiple_segments_per_shard_retire_in_arbitrary_order() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, usize::MAX);
    let l = Layout::from_size_align(SEGMENT_SIZE / 2, 4096).unwrap();
    let mut live = Vec::new();
    for i in 0..35 {
        let p = arena.try_alloc(l).unwrap();
        unsafe { p.as_ptr().write(i) };
        live.push((i, p));
    }
    assert_eq!(arena.reserved(), 35 * SEGMENT_SIZE);
    for step in [1, 2, 0] {
        live.retain(|&(i, p)| {
            assert_eq!(unsafe { p.as_ptr().read() }, i);
            if i % 3 == step {
                unsafe { arena.deallocate(p, l) };
                return false;
            }
            true
        });
        arena.collect();
        assert_eq!(arena.reserved(), live.len() * SEGMENT_SIZE);
    }
}

#[test]
fn workers_exchange_live_batches_during_growth_and_retirement() {
    let backing = Backing::default();
    let arena = Arena::new(&backing, usize::MAX);
    let workers = if cfg!(miri) { 2 } else { 8 };
    let rounds = if cfg!(miri) { 2 } else { 128 };
    let mut channels = Vec::new();
    let mut receivers = Vec::new();
    for _ in 0..workers {
        let (tx, rx) = mpsc::sync_channel::<(Vec<Owned>, u8)>(1);
        channels.push(tx);
        receivers.push(rx);
    }
    receivers.rotate_left(1);
    thread::scope(|scope| {
        for (id, (send, receive)) in channels.into_iter().zip(receivers).enumerate() {
            let arena = &arena;
            scope.spawn(move || {
                let mut local = arena.local();
                for round in 0..rounds {
                    let mut batch = Vec::new();
                    let value = (round * workers + id) as u8;
                    for size in [24, 96, 4096, 4097, 1048576, 1048576, 1048576] {
                        let l = Layout::from_size_align(size, 8).unwrap();
                        let p = local.try_alloc(l).unwrap();
                        // SAFETY: freshly allocated storage, not yet published.
                        unsafe { p.as_ptr().write(value) };
                        batch.push(Owned::new(p, l));
                    }
                    send.send((batch, value)).unwrap();
                    if round % 2 == 0 {
                        local.flush();
                    }
                    let (batch, expected) = receive.recv().unwrap();
                    for item in batch {
                        let (p, l) = item.into_parts();
                        // SAFETY: the channel transferred each allocation once.
                        unsafe {
                            assert_eq!(p.as_ptr().read(), expected);
                            local.deallocate(p, l);
                        }
                    }
                    if (round + id) % 3 == 0 {
                        arena.collect();
                    }
                }
            });
        }
    });
    arena.collect();
    assert_eq!(arena.reserved(), 0);
}
