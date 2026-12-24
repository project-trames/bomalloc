//! Fixed-size ownership transfers. Channels are part of the measured path.
//! The system heap owns all queue buffers and timing samples.
use crate::ops::{Alloc, Block};
use crate::work::{self, Sample};
use std::sync::{Barrier, mpsc};
use std::thread;
use std::time::{Duration, Instant};

const GROUP: usize = 64;
type Packet = [Block; GROUP];

fn produce(a: impl Alloc) -> Packet {
    std::array::from_fn(|_| {
        let b = Block::new(a, 64, 16);
        b.touch();
        b
    })
}

fn consume(a: impl Alloc, packet: Packet) {
    for b in packet {
        b.free(a);
    }
}

pub fn measure(a: impl Alloc, name: &str, threads: usize, scale: usize) -> (Duration, Sample) {
    let ready = Barrier::new(threads + 1);
    let start = Barrier::new(threads + 1);
    let end = Barrier::new(threads + 1);
    let task = |work: &mut dyn FnMut() -> Sample| {
        ready.wait();
        start.wait();
        let sample = work();
        end.wait();
        sample
    };
    thread::scope(|scope| {
        let mut handles = Vec::new();
        let n = 4096 * scale;
        match name {
            "remote" | "striped" | "shuffled" => {
                // Allocate and touch on the controller before timing. Each
                // consumer gets a contiguous partition or every Nth block.
                let count = 262_144 * scale;
                let mut buckets: Vec<Vec<Block>> = (0..threads)
                    .map(|_| Vec::with_capacity(count / threads))
                    .collect();
                for i in 0..count {
                    let b = Block::new(a, 64, 16);
                    b.touch();
                    let index = if name == "striped" {
                        i % threads
                    } else {
                        i * threads / count
                    };
                    buckets[index].push(b);
                }
                if name == "shuffled" {
                    let mut state = 0x8b45_9dc1_u64;
                    // Permute globally before timing so consumers return
                    // objects from unrelated slices on almost every free.
                    let mut all: Vec<_> = buckets.into_iter().flatten().collect();
                    for i in (1..all.len()).rev() {
                        state ^= state << 13;
                        state ^= state >> 7;
                        state ^= state << 17;
                        all.swap(i, state as usize % (i + 1));
                    }
                    buckets = (0..threads)
                        .map(|_| all.split_off(all.len() - count / threads))
                        .collect();
                }
                for mut blocks in buckets {
                    handles.push(scope.spawn(move || {
                        task(&mut || {
                            let count = blocks.len();
                            for b in blocks.drain(..) {
                                b.free(a);
                            }
                            Sample::count(count)
                        })
                    }));
                }
            }
            "handoff" | "fanout" | "fanin" => {
                let consumers = if name == "fanout" { threads - 1 } else { 1 };
                let producers = threads - consumers;
                let mut senders = Vec::new();
                for _ in 0..consumers {
                    let (tx, rx) = mpsc::sync_channel::<Packet>(8);
                    senders.push(tx);
                    handles.push(scope.spawn(move || {
                        task(&mut || {
                            for _ in 0..n * producers {
                                consume(a, rx.recv().unwrap());
                            }
                            Sample::count(0)
                        })
                    }));
                }
                for _ in 0..producers {
                    let senders = senders.clone();
                    handles.push(scope.spawn(move || {
                        task(&mut || {
                            for _ in 0..n {
                                for tx in &senders {
                                    tx.send(produce(a)).unwrap();
                                }
                            }
                            Sample::count(n * GROUP * consumers)
                        })
                    }));
                }
            }
            "ring" => {
                let (txs, mut rxs): (Vec<_>, Vec<_>) = (0..threads)
                    .map(|_| mpsc::sync_channel::<Packet>(8))
                    .unzip();
                rxs.rotate_left(1);
                for (tx, rx) in txs.into_iter().zip(rxs) {
                    handles.push(scope.spawn(move || {
                        task(&mut || {
                            for _ in 0..n {
                                tx.send(produce(a)).unwrap();
                                consume(a, rx.recv().unwrap());
                            }
                            Sample::count(n * GROUP)
                        })
                    }));
                }
            }
            "churn" => {
                handles.push(scope.spawn(move || {
                    task(&mut || {
                        for _ in 0..128 * scale {
                            thread::spawn(move || {
                                for _ in 0..8 {
                                    consume(a, produce(a));
                                }
                            })
                            .join()
                            .unwrap();
                        }
                        Sample::count(128 * scale * 8 * GROUP)
                    })
                }));
            }
            _ => {
                for id in 0..threads {
                    handles.push(scope.spawn(move || task(&mut || work::run(a, name, scale, id))));
                }
            }
        }
        assert_eq!(handles.len(), threads);
        ready.wait();
        let begin = Instant::now();
        start.wait();
        end.wait();
        let duration = begin.elapsed();
        let mut result = Sample::count(0);
        for h in handles {
            let sample = h.join().unwrap();
            result.operations += sample.operations;
            result.latency.extend(sample.latency);
        }
        (duration, result)
    })
}
