#![recursion_limit = "512"]

//! Host-side work with the pinned trames-memory implementation.
//! Each binary selects one global allocator for the entire process.

use std::hint::black_box;
use std::sync::{Arc, Barrier, mpsc};
use std::time::{Duration, Instant};
use trames_memory::{Memory, PAGE_SIZE, Permissions};

const BASE: u64 = 0x1000_0000;

// An empty 1 GiB address space with an interior permission split. Prepare
// the hardware layout and obtain task handles without instantiating pages.
fn sparse(rounds: usize) -> u64 {
    const SPAN: u64 = 1 << 30;
    let mut sum = 0;
    for _ in 0..rounds {
        let mut mm = Memory::default();
        mm.prepare_hardware().unwrap();
        mm.map(BASE, SPAN, Permissions::RW).unwrap();
        drop(black_box(mm.task_memory().unwrap()));
        mm.protect(BASE + PAGE_SIZE, SPAN - 2 * PAGE_SIZE, Permissions::R)
            .unwrap();
        drop(black_box(mm.task_memory().unwrap()));
        assert_eq!(mm.resident_bytes(), 0);
        assert_eq!(mm.mapped_bytes(), SPAN as usize);
        sum += mm.mapped_bytes() as u64;
        mm.unmap(BASE, SPAN).unwrap();
        assert_eq!(mm.mapped_bytes(), 0);
    }
    sum
}

// Disjoint anonymous extents, permuted allocation and reverse-order unmap.
// Each round checks the zeroes in the same virtual addresses after reuse.
fn remap(rounds: usize) -> u64 {
    let mut mm = Memory::default();
    const SLOTS: u64 = 32;
    const LEN: u64 = PAGE_SIZE * 4;
    let mut sum = 0;
    for iteration in 1..=rounds as u64 {
        for i in 0..SLOTS {
            let at = BASE + (i * 13 % SLOTS) * LEN * 2;
            mm.map(at, LEN, Permissions::RW).unwrap();
            assert_eq!(mm.read_u64(at).unwrap(), 0);
            mm.write_array(at, (iteration + i).to_le_bytes()).unwrap();
        }
        for i in (0..SLOTS).rev() {
            let at = BASE + (i * 13 % SLOTS) * LEN * 2;
            let value = mm.read_u64(at).unwrap();
            assert_eq!(value, iteration + i);
            sum += value;
            mm.unmap(at, LEN).unwrap();
        }
        assert_eq!(mm.mapped_bytes(), 0);
    }
    sum
}

const PAGES: u64 = 256;

fn populated() -> Memory {
    let mut parent = Memory::default();
    parent
        .map(BASE, PAGES * PAGE_SIZE, Permissions::RW)
        .unwrap();
    for i in 0..PAGES {
        parent
            .write_array(BASE + i * PAGE_SIZE, (i + 1).to_le_bytes())
            .unwrap();
    }
    parent
}

fn dirty(mut child: Memory, round: u64) -> u64 {
    let mut sum = 0;
    for k in 0..16 {
        let i = (k * 17 + round) % PAGES;
        let at = BASE + i * PAGE_SIZE;
        assert_eq!(child.read_u64(at).unwrap(), i + 1);
        child
            .write_array(at, (i + 2 + round).to_le_bytes())
            .unwrap();
        let actual = child.read_u64(at).unwrap();
        assert_eq!(actual, i + 2 + round);
        sum += actual;
    }
    sum
}

fn verify(parent: &Memory) {
    for i in 0..PAGES {
        assert_eq!(parent.read_u64(BASE + i * PAGE_SIZE).unwrap(), i + 1);
    }
}

fn fork(rounds: usize) -> u64 {
    let parent = populated();
    let mut sum = 0;
    for round in 0..rounds as u64 {
        sum += dirty(parent.try_fork().unwrap(), round);
    }
    verify(&parent);
    sum
}

// Transfer each child once. The receiver writes, verifies and drops it.
// The parent remains owned by the producer for its entire lifetime.
fn handoff(rounds: usize) -> (Duration, u64) {
    let parent = populated();
    let (send, recv) = mpsc::sync_channel::<Memory>(4);
    let gate = Arc::new(Barrier::new(2));
    let ready = gate.clone();
    let consumer = std::thread::spawn(move || {
        ready.wait();
        let mut sum = 0;
        for i in 0..rounds as u64 {
            sum += dirty(recv.recv().unwrap(), i);
        }
        sum
    });
    let start = Instant::now();
    gate.wait();
    for _ in 0..rounds {
        send.send(parent.try_fork().unwrap()).unwrap();
    }
    let sum = consumer.join().unwrap();
    let elapsed = start.elapsed();
    verify(&parent);
    (elapsed, sum)
}

fn independent(workers: usize, rounds: usize, case: fn(usize) -> u64) -> (Duration, u64) {
    let gate = Arc::new(Barrier::new(workers + 1));
    let handles: Vec<_> = (0..workers)
        .map(|_| {
            let ready = gate.clone();
            std::thread::spawn(move || {
                ready.wait();
                case(rounds)
            })
        })
        .collect();
    let start = Instant::now();
    gate.wait();
    let sum = handles.into_iter().map(|h| h.join().unwrap()).sum();
    (start.elapsed(), sum)
}

pub fn run() {
    let mut args = std::env::args().skip(1);
    let case = args.next().unwrap();
    let workers: usize = args.next().unwrap().parse().unwrap();
    let rounds: usize = args.next().unwrap().parse().unwrap();
    assert!(args.next().is_none() && (1..=100_000).contains(&rounds));
    let (elapsed, checksum) = match (case.as_str(), workers) {
        ("sparse", 1 | 4) => independent(workers, rounds, sparse),
        ("remap", 1 | 4) => independent(workers, rounds, remap),
        ("fork", 1 | 4) => independent(workers, rounds, fork),
        ("handoff", 2) => handoff(rounds),
        _ => panic!("invalid test pair"),
    };
    let operations = if case == "handoff" {
        rounds
    } else {
        rounds * workers
    };
    println!(
        "operations={operations} elapsed_ns={} checksum={checksum}",
        elapsed.as_nanos()
    );
}
